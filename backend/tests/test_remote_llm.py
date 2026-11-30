"""Free-tier endpoint behaviour: pacing, 429 backoff, quota exhaustion, reasoning removal."""

from __future__ import annotations

from typing import Any

import httpx2
import pytest
from openai import APIStatusError

from app.generation.remote import (
    QuotaExhausted,
    RateLimiter,
    call_with_backoff,
    endpoint_label,
    provider_kwargs,
    strip_thoughts,
)


def _err(code: int, body: Any = None, headers: dict[str, str] | None = None) -> APIStatusError:
    req = httpx2.Request("POST", "https://x/v1/chat/completions")
    return APIStatusError(
        "err", response=httpx2.Response(code, request=req, headers=headers or {}), body=body
    )


def _calls(outcomes: list[Any]) -> tuple[Any, list[float]]:
    sleeps: list[float] = []
    it = iter(outcomes)

    def call() -> Any:
        o = next(it)
        if isinstance(o, BaseException):
            raise o
        return o

    return call, sleeps


def test_strip_thoughts() -> None:
    assert strip_thoughts("<thought>plan *x*</thought>\nالإجابة: 30 يوماً") == "الإجابة: 30 يوماً"
    assert strip_thoughts("<think>a</think>OK") == "OK"
    assert strip_thoughts("<thought>cut off by max_tokens") == ""
    assert strip_thoughts("plain answer") == "plain answer"


def test_backoff_on_rate_limit_then_success() -> None:
    per_minute = {
        "error": {
            "message": "You exceeded your current quota (PerMinute)",
            "details": [{"retryDelay": "7s"}],
        }
    }
    call, sleeps = _calls([_err(429, per_minute), _err(503), "ok"])
    out = call_with_backoff(
        call, limiter=RateLimiter(0), max_retries=5, max_backoff_s=60, sleep=sleeps.append
    )
    assert out == "ok"
    assert sleeps == [7.0, 4.0]  # server's retryDelay, then exponential (2 * 2**1)


def test_daily_quota_stops_at_once() -> None:
    daily = {"error": {"message": "Quota exceeded for GenerateRequestsPerDayPerProject"}}
    call, sleeps = _calls([_err(429, daily), "never"])
    with pytest.raises(QuotaExhausted):
        call_with_backoff(
            call, limiter=RateLimiter(0), max_retries=5, max_backoff_s=60, sleep=sleeps.append
        )
    assert sleeps == []


def test_persistent_per_minute_429_is_a_failure_not_quota() -> None:
    call, sleeps = _calls([_err(429)] * 3)
    with pytest.raises(APIStatusError) as info:
        call_with_backoff(
            call, limiter=RateLimiter(0), max_retries=2, max_backoff_s=1, sleep=sleeps.append
        )
    assert len(sleeps) == 2
    assert not isinstance(info.value, QuotaExhausted)


def test_non_retryable_errors_raise_unchanged() -> None:
    call, sleeps = _calls([_err(400)])
    with pytest.raises(APIStatusError):
        call_with_backoff(
            call, limiter=RateLimiter(0), max_retries=5, max_backoff_s=1, sleep=sleeps.append
        )
    assert sleeps == []


def test_rate_limiter_spaces_calls() -> None:
    lim = RateLimiter(30)  # one call every 2 s
    assert lim.delay() == 0.0
    assert 1.9 < lim.delay() <= 2.0


def test_labels_and_provider_kwargs() -> None:
    assert endpoint_label(
        "https://generativelanguage.googleapis.com/v1beta/openai/", "gemma-4-26b-a4b-it"
    ) == ("generativelanguage.googleapis.com:gemma-4-26b-a4b-it")
    assert endpoint_label("", "bge-m3") == "local:bge-m3"
    extra = {"chat_template_kwargs": {"enable_thinking": False}}
    assert provider_kwargs(extra, True) == extra
    assert provider_kwargs(extra, False) == {}
