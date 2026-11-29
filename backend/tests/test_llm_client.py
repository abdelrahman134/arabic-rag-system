"""LLM wrapper tests against an in-memory HTTP transport (no network).

These test the wrapper's plumbing (request shape, guard, parsing), not model quality.
"""

from __future__ import annotations

import json

import httpx2
import pytest

from app.core.model_access import RemoteModelsDisabledError
from app.core.settings import Settings
from app.generation.llm_client import LLMClient


def _transport(captured: list[dict[str, object]]) -> httpx2.MockTransport:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        captured.append({"url": str(request.url), "body": body})
        return httpx2.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": body["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "مرحبا"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
            },
        )

    return httpx2.MockTransport(handler)


async def test_local_vllm_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_MODEL", "local-model")
    captured: list[dict[str, object]] = []
    client = LLMClient(Settings(), http_client=httpx2.AsyncClient(transport=_transport(captured)))
    result = await client.complete([{"role": "user", "content": "hi"}], json_mode=True)
    assert result.text == "مرحبا"
    assert result.prompt_tokens == 5
    body = captured[0]["body"]
    assert isinstance(body, dict)
    assert body["model"] == "local-model"
    assert body["temperature"] == 0.1
    assert body["response_format"] == {"type": "json_object"}
    assert str(captured[0]["url"]).startswith("http://vllm:8000/v1/")


async def test_remote_same_code_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOW_REMOTE_MODELS", "true")
    monkeypatch.setenv("LLM_PROVIDER", "remote")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.example.com/v1")
    monkeypatch.setenv("LLM_API_KEY", "k")
    captured: list[dict[str, object]] = []
    client = LLMClient(Settings(), http_client=httpx2.AsyncClient(transport=_transport(captured)))
    await client.complete([{"role": "user", "content": "hi"}])
    assert str(captured[0]["url"]).startswith("https://api.example.com/v1/")


def test_remote_refused_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "remote")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.example.com/v1")
    with pytest.raises(RemoteModelsDisabledError):
        LLMClient(Settings())


async def test_guard_rechecked_per_call(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings()
    captured: list[dict[str, object]] = []
    client = LLMClient(settings, http_client=httpx2.AsyncClient(transport=_transport(captured)))
    settings.llm.base_url = "https://api.example.com/v1"  # mutated after construction
    with pytest.raises(RemoteModelsDisabledError):
        await client.complete([{"role": "user", "content": "hi"}])
    assert captured == []


async def test_stream_yields_deltas() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        assert body["stream"] is True
        events = []
        for i, piece in enumerate(["أجب", " هنا"]):
            chunk = {
                "id": "x",
                "object": "chat.completion.chunk",
                "created": 0,
                "model": "m",
                "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}],
            }
            events.append(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n")
            del i
        events.append("data: [DONE]\n\n")
        return httpx2.Response(
            200, content="".join(events).encode(), headers={"content-type": "text/event-stream"}
        )

    client = LLMClient(
        Settings(), http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    )
    out = [d async for d in client.stream([{"role": "user", "content": "x"}])]
    assert "".join(out) == "أجب هنا"
