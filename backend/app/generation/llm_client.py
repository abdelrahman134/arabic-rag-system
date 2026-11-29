"""The only path to the generation LLM: an OpenAI-compatible client wrapper.

The same code talks to local vLLM (production) and to a hosted OpenAI-compatible API
(development, synthetic data only); the switch is configuration only (``LLM_PROVIDER``,
``LLM_BASE_URL``, ``LLM_API_KEY``, ``LLM_MODEL``). Every call re-checks the
``ALLOW_REMOTE_MODELS`` guard.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any, cast

import httpx2
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel

from app.core.model_access import assert_endpoint_allowed
from app.core.settings import Settings

ChatMessage = dict[str, str]


class LLMResult(BaseModel):
    """Result of a non-streaming completion."""

    text: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    finish_reason: str | None = None


def _to_params(messages: Sequence[ChatMessage]) -> list[ChatCompletionMessageParam]:
    return [cast(ChatCompletionMessageParam, dict(m)) for m in messages]


class LLMClient:
    """Thin async wrapper around an OpenAI-compatible chat-completions endpoint."""

    def __init__(self, settings: Settings, http_client: httpx2.AsyncClient | None = None) -> None:
        """Create the client.

        Args:
            settings: Application settings (uses ``settings.llm``).
            http_client: Optional custom HTTP client (used by tests).
        """
        self._settings = settings
        cfg = settings.llm
        assert_endpoint_allowed("llm", cfg.provider, cfg.base_url, settings)
        # vLLM ignores the key; a placeholder keeps the SDK happy.
        api_key = cfg.api_key.get_secret_value() or "not-needed-for-local-vllm"
        self._client = AsyncOpenAI(
            base_url=cfg.base_url,
            api_key=api_key,
            timeout=cfg.timeout_s,
            max_retries=1,
            http_client=http_client,
        )

    def _check(self) -> None:
        cfg = self._settings.llm
        assert_endpoint_allowed("llm", cfg.provider, cfg.base_url, self._settings)

    def _params(
        self, temperature: float | None, max_tokens: int | None, json_mode: bool
    ) -> dict[str, Any]:
        cfg = self._settings.llm
        params: dict[str, Any] = {
            "model": cfg.model,
            "temperature": cfg.temperature if temperature is None else temperature,
            "max_tokens": max_tokens or cfg.max_output_tokens,
        }
        if json_mode:
            params["response_format"] = {"type": "json_object"}
        return params

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> LLMResult:
        """Run one chat completion and return the full text."""
        self._check()
        resp = await self._client.chat.completions.create(
            messages=_to_params(messages),
            **self._params(temperature, max_tokens, json_mode),
        )
        choice = resp.choices[0]
        usage = resp.usage
        return LLMResult(
            text=choice.message.content or "",
            model=resp.model,
            prompt_tokens=usage.prompt_tokens if usage else None,
            completion_tokens=usage.completion_tokens if usage else None,
            finish_reason=choice.finish_reason,
        )

    async def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        """Stream a chat completion, yielding text deltas."""
        self._check()
        params = self._params(temperature, max_tokens, json_mode=False)
        stream = await self._client.chat.completions.create(
            messages=_to_params(messages),
            model=params["model"],
            temperature=params["temperature"],
            max_tokens=params["max_tokens"],
            stream=True,
        )
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    async def aclose(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.close()
