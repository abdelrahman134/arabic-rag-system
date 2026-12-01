"""Production guard: unsafe settings stop the API in APP_ENV=production."""

from __future__ import annotations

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
