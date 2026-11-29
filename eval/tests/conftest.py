"""Shared fixtures for eval tests: one generated corpus per test session."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from eval.generate_corpus.__main__ import generate

SEED = 20261129


@pytest.fixture(scope="session")
def corpus(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if shutil.which("soffice") is None:
        pytest.skip("LibreOffice missing")
    out = tmp_path_factory.mktemp("corpus")
    generate(out, SEED, force=True)
    return out
