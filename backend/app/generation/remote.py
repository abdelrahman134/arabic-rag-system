"""Shared behaviour for hosted LLM endpoints (development; free tiers).

* **Pacing:** at most ``requests_per_minute`` calls per endpoint and process.
* **429 / 503:** retried with exponential backoff (honouring ``Retry-After``), up to
  ``max_retries_429`` times.
* **Quota exhausted:** a 429 that names a daily/billing limit, or a 429
  that is still returned after all retries, raises :class:`QuotaExhausted`. Callers stop
  calling and mark their outputs instead of failing the run.
* **Visible reasoning:** some open-weight models served by hosted APIs always think
  (Gemma 4 on the Gemini API rejects every option to turn it off). ``<thought>`` /
  ``<think>`` blocks are removed from the returned text.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse

from openai import APIStatusError

_THOUGHT = re.compile(r"<(thought|think)>.*?</\1>\s*", re.DOTALL | re.IGNORECASE)
_OPEN_THOUGHT = re.compile(r"<(thought|think)>.*\Z", re.DOTALL | re.IGNORECASE)
# Per-minute limits also say "quota" (Gemini: "You exceeded your current quota ...
# PerMinute"): only a daily/billing limit means the quota is gone for this run.
_DAILY_QUOTA = re.compile(r"per ?day|perday|daily|billing|credits", re.IGNORECASE)
_RETRY_DELAY = re.compile(r'"?retryDelay"?\s*:\s*"?(\d+(?:\.\d+)?)s')
RETRYABLE = {429, 500, 502, 503, 504}


class QuotaExhausted(RuntimeError):
    """The provider's (free) quota is used up: stop calling, mark outputs."""


def strip_thoughts(text: str) -> str:
    """Remove reasoning blocks; an unterminated block (cut by max_tokens) leaves nothing."""
    text = _THOUGHT.sub("", text)
    return _OPEN_THOUGHT.sub("", text).strip()


def endpoint_label(base_url: str, model: str) -> str:
    """``host:model`` for reports (``local:model`` for in-process models)."""
    host = urlparse(base_url).hostname if base_url else None
    return f"{host or 'local'}:{model}"


class RateLimiter:
    """Minimum interval between calls to one endpoint (thread-safe)."""

    def __init__(self, requests_per_minute: int) -> None:
        """``0`` disables pacing."""
        self.interval = 60.0 / requests_per_minute if requests_per_minute > 0 else 0.0
        self._next = 0.0
        self._lock = threading.Lock()

    def delay(self) -> float:
        """Reserve the next slot; return how long the caller must wait first."""
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + self.interval
            return start - now


_LIMITERS: dict[tuple[str, str, int], RateLimiter] = {}
_LIMITERS_LOCK = threading.Lock()


def limiter_for(base_url: str, model: str, rpm: int) -> RateLimiter:
    """One limiter per (endpoint, model, rpm) in this process."""
    key = (base_url, model, rpm)
    with _LIMITERS_LOCK:
        if key not in _LIMITERS:
            _LIMITERS[key] = RateLimiter(rpm)
        return _LIMITERS[key]


def _body_text(exc: APIStatusError) -> str:
    if isinstance(exc.body, dict | list):
        return json.dumps(exc.body)
    return str(exc.body) if exc.body is not None else str(exc)


def _retry_after(exc: APIStatusError) -> float | None:
    try:
        value = exc.response.headers.get("retry-after")
        if value:
            return float(value)
    except (ValueError, AttributeError):
        pass
    m = _RETRY_DELAY.search(_body_text(exc))  # Google puts it in the body (RetryInfo)
    return float(m.group(1)) if m else None


def _is_quota(exc: APIStatusError) -> bool:
    return exc.status_code == 429 and bool(_DAILY_QUOTA.search(_body_text(exc)))


def _wait_for(exc: APIStatusError, attempt: int, max_backoff_s: float) -> float:
    after = _retry_after(exc)
    return min(max_backoff_s, after if after is not None else 2.0 * 2**attempt)


def call_with_backoff[T](
    call: Callable[[], T],
    *,
    limiter: RateLimiter,
    max_retries: int,
    max_backoff_s: float,
    sleep: Callable[[float], None] = time.sleep,
    on_retry: Callable[[int, float], None] | None = None,
) -> T:
    """Paced call with backoff on 429/5xx; raises QuotaExhausted when the quota is gone."""
    attempt = 0
    while True:
        wait = limiter.delay()
        if wait > 0:
            sleep(wait)
        try:
            return call()
        except APIStatusError as exc:
            if exc.status_code not in RETRYABLE:
                raise
            if _is_quota(exc):
                raise QuotaExhausted(f"HTTP {exc.status_code}: daily quota exhausted") from exc
            if attempt >= max_retries:
                if exc.status_code == 429:
                    raise QuotaExhausted(
                        f"HTTP 429 after {attempt} retries: rate limit not recovering"
                    ) from exc
                raise
            delay = _wait_for(exc, attempt, max_backoff_s)
            if on_retry:
                on_retry(exc.status_code, delay)
            sleep(delay)
            attempt += 1


async def acall_with_backoff[T](
    call: Callable[[], Awaitable[T]],
    *,
    limiter: RateLimiter,
    max_retries: int,
    max_backoff_s: float,
    on_retry: Callable[[int, float], None] | None = None,
) -> T:
    """Async version of :func:`call_with_backoff`."""
    attempt = 0
    while True:
        wait = limiter.delay()
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            return await call()
        except APIStatusError as exc:
            if exc.status_code not in RETRYABLE:
                raise
            if _is_quota(exc):
                raise QuotaExhausted(f"HTTP {exc.status_code}: daily quota exhausted") from exc
            if attempt >= max_retries:
                if exc.status_code == 429:
                    raise QuotaExhausted(
                        f"HTTP 429 after {attempt} retries: rate limit not recovering"
                    ) from exc
                raise
            delay = _wait_for(exc, attempt, max_backoff_s)
            if on_retry:
                on_retry(exc.status_code, delay)
            await asyncio.sleep(delay)
            attempt += 1


def provider_kwargs(extra: dict[str, Any], send_template_kwargs: bool) -> dict[str, Any]:
    """Request extras: Qwen-style ``chat_template_kwargs`` only where the server accepts them
    (vLLM yes; Google's endpoint rejects unknown fields with HTTP 400)."""
    return dict(extra) if send_template_kwargs else {}
