from __future__ import annotations

import logging

import pytest

from app.core.model_access import (
    RemoteModelsDisabledError,
    assert_endpoint_allowed,
    is_private_host,
    validate_model_access,
)
from app.core.settings import ModelProvider, Settings


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("vllm", True),
        ("localhost", True),
        ("127.0.0.1", True),
        ("10.2.3.4", True),
        ("192.168.1.20", True),
        ("[::1]", True),
        ("api.openai.com", False),
        ("8.8.8.8", False),
        ("", False),
    ],
)
def test_is_private_host(host: str, expected: bool) -> None:
    assert is_private_host(host) is expected


def test_extra_local_hosts() -> None:
    assert is_private_host("llm.corp.internal", ["LLM.corp.internal"])


def test_remote_blocked_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "remote")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.example.com/v1")
    with pytest.raises(RemoteModelsDisabledError, match="ALLOW_REMOTE_MODELS"):
        validate_model_access(Settings())


def test_local_provider_with_public_host_is_treated_as_remote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("EMBEDDING_BASE_URL", "https://embeddings.example.com")
    with pytest.raises(RemoteModelsDisabledError, match="embedding"):
        validate_model_access(Settings())


def test_remote_allowed_logs_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("ALLOW_REMOTE_MODELS", "true")
    monkeypatch.setenv("LLM_PROVIDER", "remote")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.example.com/v1")
    with caplog.at_level(logging.WARNING):
        remote = validate_model_access(Settings())
    assert remote == ["llm"]
    assert any("ALLOW_REMOTE_MODELS is ON" in r.message for r in caplog.records)


def test_warning_even_when_all_local(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("ALLOW_REMOTE_MODELS", "true")
    with caplog.at_level(logging.WARNING):
        assert validate_model_access(Settings()) == []
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_defaults_pass_silently(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        assert validate_model_access(Settings()) == []
    assert not caplog.records


def test_in_process_local_model_allowed() -> None:
    assert_endpoint_allowed("embedding", ModelProvider.LOCAL, "", Settings())
