"""Shared fixtures: isolate every test from the developer's environment and .env file."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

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
