"""The secret scanner must catch real-looking credentials and never print values."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "secret_scan.py"
_spec = importlib.util.spec_from_file_location("secret_scan", _PATH)
assert _spec and _spec.loader
ss = importlib.util.module_from_spec(_spec)
sys.modules["secret_scan"] = ss
_spec.loader.exec_module(ss)

# Fake credentials assembled at runtime so this file itself never matches a pattern.
FAKE_HF = "hf_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7"
FAKE_GH = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2"
FAKE_AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
FAKE_PEM = "-----BEGIN OPENSSH " + "PRIVATE KEY-----"
FAKE_ASSIGN = "API" + '_KEY="Zq81-kd92Lmx0PqWv7Ys"'


def _scan(lines: list[str], names: list[str] | None = None) -> list[str]:
    return ss.scan(((f"f{i}.py", i, t) for i, t in enumerate(lines, 1)), names or [])


@pytest.mark.parametrize(
    "line",
    [
        f'token = "{FAKE_HF}"',
        f"export GH={FAKE_GH}",
        f"aws={FAKE_AWS}",
        FAKE_PEM,
        FAKE_ASSIGN,
    ],
)
def test_detects(line: str) -> None:
    assert _scan([line])


@pytest.mark.parametrize(
    "line",
    [
        "LLM_API_KEY=",
        "password_min_length: int = 12",
        "AUTH_JWT_SECRET=change-me",
        "hf_hub_download(repo_id=...)",
        "token_count = 400",
    ],
)
def test_ignores_harmless(line: str) -> None:
    assert _scan([line]) == []


def test_env_value_found_but_never_printed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    value = "q" + "7Rk2pLm9Xv3Nz8Wt"  # no known prefix: only the exact-value check can find it
    monkeypatch.setenv("MY_SERVICE_TOKEN", value)
    findings = _scan([f"leak: {value}"])
    assert any("MY_SERVICE_TOKEN" in f for f in findings)
    assert all(value not in f for f in findings)
    print("\n".join(findings))
    assert value not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        (".env", True),
        ("backend/.env.local", True),
        (".env.example", False),
        ("certs/server.key", True),
        ("id_rsa", True),
        ("credentials.json", True),
        ("configs/profile_12gb.env", False),
        ("app/core/token_utils.py", False),
        ("eval/real_world/files/my_upload.pdf", True),
        ("eval/real_world/originals/report.pdf", True),
        ("eval/corpus/hr/leave_policy_v1.docx", True),
        ("eval/real_world/sources.yaml", False),
        ("tmp_eval.env", True),
        ("tmp_ruff_head/query.py", True),
        ("server.env", True),
        ("configs/production.env.bak.20261210-0955", True),
        ("docker-compose.prod.yml.bak-before-v0.31", True),
        ("D/backups/sealed_phase37/sealed_expected.json", True),
        ("configs/dev_groq_free.env", False),
    ],
)
def test_forbidden_file_names(name: str, bad: bool) -> None:
    assert bool(_scan([], [name])) is bad


def test_placeholder_env_values_are_not_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOME_API_TOKEN", "proxy-injected")
    assert _scan(['api_key="proxy-injected"']) == []
    monkeypatch.setenv("SOME_API_TOKEN", "q" + "Zx81Lm29Vb47Pk")
    assert _scan(["value: q" + "Zx81Lm29Vb47Pk"])  # a real-looking value is still caught
