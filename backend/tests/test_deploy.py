"""Deployment files stay consistent and keep the offline/no-egress design."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text("utf-8"))
IMAGES = {
    line.strip()
    for line in (ROOT / "configs" / "images.txt").read_text("utf-8").splitlines()
    if line.strip() and not line.startswith("#")
}


def _image(spec: str) -> str:
    """``${VAR:-default}`` -> default."""
    m = re.fullmatch(r"\$\{\w+:-(.+)\}", spec)
    return m.group(1) if m else spec


def test_third_party_images_are_in_the_bundle_list() -> None:
    used = {_image(s["image"]) for s in COMPOSE["services"].values() if "image" in s}
    third = {i for i in used if not i.startswith("rag-")}
    assert third == IMAGES, f"compose uses {third}, configs/images.txt lists {IMAGES}"
    assert all(":" in i and not i.endswith(":latest") for i in IMAGES)  # exact tags


def test_only_nginx_is_published_and_the_network_has_no_egress() -> None:
    assert COMPOSE["networks"]["internal"]["internal"] is True
    for name, svc in COMPOSE["services"].items():
        nets = set(svc.get("networks", []))
        if name == "frontend":
            assert nets == {"internal", "edge"} and svc.get("ports")
        elif name == "ssb-gateway":  # the only way out: to the one address of the vessel source
            assert nets == {"internal", "edge"} and "ports" not in svc
            assert set(svc["environment"]) == {"SSB_SOURCE_URL"}  # no password, no other secret
            assert "volumes" not in svc and svc["read_only"] and svc["cap_drop"] == ["ALL"]
            assert svc["command"] == ["python", "-m", "app.ssb_import.gateway"]
        else:
            assert nets == {"internal"}, name
            assert "ports" not in svc, f"{name} must not publish ports"


def test_an_import_leaves_the_processor_to_the_chat() -> None:
    assert COMPOSE["services"]["ssb-scheduler"]["cpu_shares"] <= 64  # the others have 1024


def test_production_template_is_safe() -> None:
    env = dict(
        line.split("=", 1)[0:2]
        for line in (ROOT / "configs" / "production.env").read_text("utf-8").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    env = {k: v.split("#")[0].strip() for k, v in env.items()}
    assert env["ALLOW_REMOTE_MODELS"] == "false" and env["APP_ENV"] == "production"
    assert env["AUTH_COOKIE_SECURE"] == "true"
    for secret in ("POSTGRES_PASSWORD", "AUTH_JWT_SECRET", "QDRANT_API_KEY"):
        assert env[secret] == "__GENERATE__", f"{secret} must be generated at install"
    backend_env = COMPOSE["x-backend"]["environment"]
    assert backend_env["ALLOW_REMOTE_MODELS"] == "false"
    assert backend_env["APP_ENV"] == "production"


def test_models_are_mounted_read_only() -> None:
    for name in ("api", "worker", "vllm", "llamacpp"):
        svc = COMPOSE["services"][name]
        vols = svc.get("volumes") or COMPOSE["x-backend"]["volumes"]
        assert "./models:/models:ro" in vols, name


def test_llm_runtimes_are_profiles_behind_one_alias() -> None:
    svcs = COMPOSE["services"]
    for name in ("vllm", "llamacpp"):
        assert svcs[name]["profiles"] == [name]
        assert svcs[name]["networks"]["internal"]["aliases"] == ["llm"]
    env = COMPOSE["x-backend"]["environment"]
    assert env["LLM_BASE_URL"] == "http://llm:8000/v1" and env["LOCAL_MODEL_HOSTS"] == "llm"
    deps = svcs["api"]["depends_on"]
    assert deps["vllm"]["required"] is False and deps["llamacpp"]["required"] is False
