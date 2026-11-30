"""Shared fixtures: isolate every test from the developer's environment and .env file."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.core.settings import get_settings

_PREFIXES = (
    "LLM_",
    "EMBEDDING_",
    "RERANKER_",
    "OCR_",
    "VLM_",
    "POSTGRES_",
    "QDRANT_",
    "CHUNK_",
    "RETRIEVAL_",
    "CONCURRENCY_",
    "AUTH_",
    "ALLOW_REMOTE_MODELS",
    "LOCAL_MODEL_HOSTS",
    "APP_ENV",
    "LOG_",
    "REDIS_URL",
    "DEFAULT_DOCUMENT_ROLES",
    "DIGIT_STYLE",
)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Run each test in an empty directory (no .env) with project env vars removed."""
    for key in list(os.environ):
        if key.upper().startswith(_PREFIXES):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# --------------------------------------------------------------------------- integration
_REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def pg_env() -> Iterator[dict[str, str]]:
    """A fresh, migrated test database on the compose Postgres; skips if unavailable."""
    import psycopg
    from dotenv import dotenv_values

    env_file = _REPO / ".env"
    if not env_file.exists():
        pytest.skip("no .env with POSTGRES_* settings")
    values = {k: v for k, v in dotenv_values(env_file).items() if v is not None}
    base = {k: values[k] for k in values if k.startswith("POSTGRES_")}
    dbname = f"rag_test_{os.getpid()}"
    admin = (
        f"host={base.get('POSTGRES_HOST', 'localhost')} "
        f"port={base.get('POSTGRES_PORT', '5432')} user={base.get('POSTGRES_USER', 'rag')} "
        f"password={base.get('POSTGRES_PASSWORD', '')} dbname=postgres"
    )
    try:
        conn = psycopg.connect(admin, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("Postgres not reachable (run `make up`)")
    conn.execute(f'DROP DATABASE IF EXISTS "{dbname}"')
    conn.execute(f'CREATE DATABASE "{dbname}"')
    env = {**base, "POSTGRES_DB": dbname}
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    get_settings.cache_clear()
    try:
        from app.cli import cmd_db_upgrade

        cmd_db_upgrade(None, get_settings())  # type: ignore[arg-type]
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_settings.cache_clear()
    yield env
    from app.db.session import _engine

    _engine.cache_clear()
    conn.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
    conn.close()


@pytest.fixture
def db_settings(pg_env: dict[str, str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """Settings pointing at the test database, with storage in a temp dir; tables emptied."""
    from sqlalchemy import text

    from app.core.settings import Settings
    from app.db.session import get_engine

    for k, v in pg_env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path / "storage"))
    settings = Settings()
    with get_engine(settings).begin() as c:
        c.execute(
            text(
                "TRUNCATE roles, documents, document_versions, units, extraction_attempts, chunks, "
                "tables, ingest_runs, ingest_jobs, llm_cache, model_output_cache CASCADE"
            )
        )
    return settings
