"""Enrichment LLM client: cached, cost-counted, failure-tolerant (owner requirements).

* Cache: ``llm_cache`` keyed by sha256(model | prompt name | prompt version | input hash).
  A cache hit never calls the API.
* Counting: calls, cache hits, prompt/completion tokens and failures are added to the
  pipeline stats and summed into ``ingest_runs.stats`` per run.
* Failures: errors return ``None`` (callers mark chunks). A circuit breaker stops calling
  after ``ENRICH_BREAKER_FAILURES`` consecutive failures, or immediately on 401/402/403
  (auth / no credits), for ``ENRICH_BREAKER_RESET_S`` seconds.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from openai import APIStatusError, OpenAI
from sqlalchemy.orm import Session

from app.core.model_access import assert_endpoint_allowed
from app.core.settings import Settings
from app.db.models import LLMCache
from app.generation.prompts import PromptTemplate

logger = logging.getLogger(__name__)
NON_RETRYABLE = {401, 402, 403}


def sha256(text: str) -> str:
    """Hex SHA-256 of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _error_message(exc: APIStatusError) -> str:
    """The provider's error message from the response body (never request headers)."""
    body = exc.body
    if isinstance(body, dict):
        err = body.get("error", body)
        msg = err.get("message", err) if isinstance(err, dict) else err
        return str(msg)[:300]
    try:
        return exc.response.text[:300]
    except Exception:
        return str(exc)[:300]


@dataclass
class Breaker:
    """Consecutive-failure circuit breaker shared by one worker process."""

    threshold: int
    reset_s: int
    failures: int = 0
    open_until: float = 0.0
    reason: str = ""

    def allow(self) -> bool:
        """Whether a call may be attempted now."""
        return time.monotonic() >= self.open_until

    def success(self) -> None:
        """Reset after a successful call."""
        self.failures, self.reason = 0, ""

    def failure(self, reason: str, *, fatal: bool) -> None:
        """Record a failure; open the breaker when the threshold is reached."""
        self.failures += 1
        self.reason = reason
        if fatal or self.failures >= self.threshold:
            self.open_until = time.monotonic() + self.reset_s


@dataclass
class EnrichResult:
    """Outcome of one enrichment request."""

    text: str | None
    status: str  # ok | cached | failed | skipped_unavailable | disabled
    error: str | None = None


@dataclass
class EnrichmentClient:
    """Calls the enrichment LLM through the OpenAI-compatible API."""

    settings: Settings
    breaker: Breaker = field(init=False)
    _client: Any = field(default=None, init=False)

    def __post_init__(self) -> None:
        """Create the breaker from settings."""
        cfg = self.settings.enrich
        self.breaker = Breaker(cfg.breaker_failures, cfg.breaker_reset_s)

    @property
    def model(self) -> str:
        """Configured model id."""
        return self.settings.enrich.model

    def _client_or_create(self) -> Any:
        cfg = self.settings.enrich
        assert_endpoint_allowed("enrich", cfg.provider, cfg.base_url, self.settings)
        if self._client is None:
            # For hosted APIs whose key is injected by a network proxy, any placeholder works.
            self._client = OpenAI(
                base_url=cfg.base_url,
                api_key=cfg.api_key.get_secret_value() or "key-supplied-by-network-proxy",
                timeout=cfg.timeout_s,
                max_retries=1,
            )
        return self._client

    def complete(
        self, session: Session, prompt: PromptTemplate, values: dict[str, str], stats: Counter[str]
    ) -> EnrichResult:
        """Render ``prompt`` with ``values`` and return the (cached) completion."""
        cfg = self.settings.enrich
        if not cfg.enabled:
            return EnrichResult(None, "disabled")
        input_hash = sha256(json.dumps(values, ensure_ascii=False, sort_keys=True))
        key = sha256(f"{cfg.model}|{prompt.name}|{prompt.version}|{input_hash}")
        cached = session.get(LLMCache, key)
        if cached is not None:
            stats["llm_cache_hits"] += 1
            return EnrichResult(cached.output, "cached")
        if not self.breaker.allow():
            stats["llm_skipped_breaker_open"] += 1
            return EnrichResult(None, "skipped_unavailable", self.breaker.reason)
        extra: dict[str, Any] = {}
        if cfg.disable_thinking:
            extra["chat_template_kwargs"] = {"enable_thinking": False}
        kwargs: dict[str, Any] = {
            "model": cfg.model,
            "temperature": 0.0,
            "max_tokens": prompt.max_tokens,
            "extra_body": extra,
            "messages": prompt.render(**values),
        }
        if prompt.json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        stats["llm_calls"] += 1
        try:
            resp = self._client_or_create().chat.completions.create(**kwargs)
        except APIStatusError as exc:
            reason = f"HTTP {exc.status_code}: {_error_message(exc)}"
            self.breaker.failure(reason, fatal=exc.status_code in NON_RETRYABLE)
            stats["llm_failures"] += 1
            logger.warning("enrichment call failed", extra={"reason": reason})
            return EnrichResult(None, "failed", reason)
        except Exception as exc:  # network, timeout, guard: never fail ingestion
            reason = f"{type(exc).__name__}: {str(exc)[:200]}"
            self.breaker.failure(reason, fatal=False)
            stats["llm_failures"] += 1
            logger.warning("enrichment call failed", extra={"reason": reason})
            return EnrichResult(None, "failed", reason)
        self.breaker.success()
        text = (resp.choices[0].message.content or "").strip()
        usage = resp.usage
        stats["llm_prompt_tokens"] += usage.prompt_tokens if usage else 0
        stats["llm_completion_tokens"] += usage.completion_tokens if usage else 0
        session.merge(
            LLMCache(
                key=key,
                model=cfg.model,
                prompt_name=prompt.name,
                prompt_version=prompt.version,
                input_hash=input_hash,
                output=text,
                prompt_tokens=usage.prompt_tokens if usage else None,
                completion_tokens=usage.completion_tokens if usage else None,
            )
        )
        return EnrichResult(text, "ok")
