"""Production guard: unsafe settings stop the API in APP_ENV=production."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.production import enforce_production, production_problems
from app.core.settings import Settings

GOOD = {
    "APP_ENV": "production",
    "AUTH_JWT_SECRET": "q" * 48,
    "POSTGRES_PASSWORD": "Zk3" * 8,
    "ALLOW_REMOTE_MODELS": "false",
}


def _settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> Settings:
    for k, v in {**GOOD, **env}.items():
        monkeypatch.setenv(k, v)
    return Settings()


def test_safe_production_settings_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _settings(monkeypatch)
    assert [p for p in production_problems(s) if p[0] == "error"] == []
    enforce_production(s)


@pytest.mark.parametrize(
    ("env", "code"),
    [
        ({"ALLOW_REMOTE_MODELS": "true"}, "remote_models"),
        ({"AUTH_JWT_SECRET": "change-me-to-a-long-random-string"}, "jwt_secret"),
        ({"POSTGRES_PASSWORD": "short"}, "db_password"),
        ({"AUTH_COOKIE_SECURE": "false"}, "cookie_secure"),
    ],
)
def test_unsafe_settings_refused(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], code: str
) -> None:
    s = _settings(monkeypatch, **env)
    assert code in [c for _, c, _ in production_problems(s)]
    with pytest.raises(RuntimeError, match="unsafe production settings"):
        enforce_production(s)


def test_development_is_not_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    enforce_production(_settings(monkeypatch, APP_ENV="development", ALLOW_REMOTE_MODELS="true"))


def test_doctor_runs_every_check(db_settings: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    from app.doctor import FAIL, OK, report, run

    results = run(db_settings)
    names = [r.name for r in results]
    assert names == [
        "settings",
        "database",
        "redis",
        "qdrant",
        "models",
        "llm",
        "tools",
        "gpu",
        "disk",
        "egress",
    ]
    assert next(r for r in results if r.name == "database").status != FAIL
    assert next(r for r in results if r.name == "disk").status in (OK, "WARN")  # WARN < 10 % free
    code = report(results)
    out = capsys.readouterr().out
    assert "ok," in out and code == (1 if any(r.status == FAIL for r in results) else 0)


def test_driver_version_parsing(tmp_path: Path) -> None:
    from app.doctor import driver_version

    f = tmp_path / "version"
    f.write_text(
        "NVRM version: NVIDIA UNIX x86_64 Kernel Module  580.65.06  Sun Jul 27 06:54:38 UTC 2025\\n"
    )
    assert driver_version(f) == "580.65.06"
    f.write_text(
        "NVRM version: NVIDIA UNIX Open Kernel Module for x86_64  575.57.08  Release Build\\n"
    )
    assert driver_version(f) == "575.57.08"
    assert driver_version(tmp_path / "missing") is None


@pytest.mark.parametrize(
    ("driver", "cuda", "runtime", "cc", "ok"),
    [
        ("580.65.06", "13.2", "vllm", (8, 9), True),  # Ada, current driver
        ("575.57.08", "13.2", "vllm", (8, 6), False),  # driver too old for CUDA 13
        ("575.57.08", "12.6", "llamacpp", (8, 6), True),  # the CUDA 12 fallback
        ("575.57.08", "12.6", "vllm", (8, 6), False),  # vLLM image is CUDA 13
        ("550.120", "12.6", "llamacpp", (8, 6), False),  # llama.cpp image needs 570
        ("580.65.06", "13.2", "vllm", (7, 0), False),  # Volta: CUDA 13 dropped it
        ("580.65.06", "12.6", "llamacpp", (7, 0), True),  # Volta on the fallback
        ("580.65.06", "12.6", "llamacpp", (12, 0), False),  # Blackwell needs CUDA 13
        (None, "13.2", "vllm", None, False),
    ],
)
def test_cuda_compatibility(
    driver: str | None, cuda: str, runtime: str, cc: tuple[int, int] | None, ok: bool
) -> None:
    from app.doctor import cuda_compatibility

    assert (cuda_compatibility(driver, cuda, runtime, cc) == []) is ok
