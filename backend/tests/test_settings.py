from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.settings import Device, ModelProvider, Settings


def test_defaults_are_local_and_safe() -> None:
    s = Settings()
    assert s.allow_remote_models is False
    for ep in s.model_endpoints().values():
        assert ep.provider is ModelProvider.LOCAL
    assert s.embedding.device is Device.CPU
    assert s.chunking.target_tokens == 400
    assert s.retrieval.verification_enabled is False
    assert s.ui_default_language == "ar"
    assert s.admin_can_view_deleted_history is False


def test_prefixed_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "remote")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setenv("LLM_MODEL", "some/model")
    monkeypatch.setenv("EMBEDDING_DEVICE", "cuda")
    monkeypatch.setenv("CHUNK_TARGET_TOKENS", "300")
    s = Settings()
    assert s.llm.provider is ModelProvider.REMOTE
    assert s.llm.model == "some/model"
    assert s.embedding.device is Device.CUDA
    assert s.chunking.target_tokens == 300


def test_env_file_is_read(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("RERANKER_TOP=1\nRETRIEVAL_RERANK_TOP_K=8\n", "utf-8")
    assert Settings().retrieval.rerank_top_k == 8


def test_csv_lists(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_DOCUMENT_ROLES", "chat_user, hr ,")
    monkeypatch.setenv("LOCAL_MODEL_HOSTS", "llm.corp.internal")
    s = Settings()
    assert s.default_document_roles == ["chat_user", "hr"]
    assert s.local_model_hosts == ["llm.corp.internal"]


def test_remote_requires_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCR_PROVIDER", "remote")
    with pytest.raises(ValidationError, match="base_url"):
        Settings()


def test_temperature_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_TEMPERATURE", "0.7")
    with pytest.raises(ValidationError):
        Settings()


def test_parent_must_exceed_child(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHUNK_TARGET_TOKENS", "2000")
    with pytest.raises(ValidationError, match="PARENT"):
        Settings()


def test_secrets_not_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "sk-very-secret")
    s = Settings()
    assert "sk-very-secret" not in repr(s)
    assert s.llm.api_key.get_secret_value() == "sk-very-secret"


@pytest.mark.parametrize("profile", ["profile_12gb.env", "profile_24gb_plus.env"])
def test_hardware_profiles_load(profile: str, monkeypatch: pytest.MonkeyPatch) -> None:
    src = Path(__file__).resolve().parents[2] / "configs" / profile
    Path(".env").write_text(src.read_text("utf-8"), "utf-8")
    s = Settings()
    assert s.allow_remote_models is False
    assert s.llm.provider is ModelProvider.LOCAL


def test_env_example_loads() -> None:
    src = Path(__file__).resolve().parents[2] / ".env.example"
    Path(".env").write_text(src.read_text("utf-8"), "utf-8")
    s = Settings()
    assert s.allow_remote_models is False
