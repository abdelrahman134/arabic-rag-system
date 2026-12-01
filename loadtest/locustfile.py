"""Load test: N concurrent users asking a realistic mix of questions (CLAUDE.md §12).

    make load-test HOST=https://rag.example.local USERS=50 DURATION=15m

Environment:
    LOADTEST_USERNAME / LOADTEST_PASSWORD  an account with the chat permission (one
                                           session per simulated user is created)
    LOADTEST_QUESTIONS                     JSONL with {"question": ...} per line (default:
                                           the synthetic evaluation set; use the client's
                                           own questions on real data)
    LOADTEST_THINK_S                       pause between questions, "min-max" seconds
                                           (default 20-60)
    LOADTEST_INSECURE=1                    accept a self-signed certificate

Metrics: "chat: answer" = time from sending the question to the ``answer`` event (what
the user waits for, queue included); "chat: started" = time until a slot was free
(queueing). Failures: HTTP errors, ``error`` events (queue_full, answer_failed) and
streams that end without an answer. The p95 of "chat: answer" is the number to compare
with the 30 s target (``loadtest/report.py``).
"""

from __future__ import annotations

import json
import os
import random
import time
from pathlib import Path
from typing import Any

from locust import HttpUser, between, events, task

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_QUESTIONS = ROOT / "eval" / "datasets" / "synthetic_v1.jsonl"


def _questions() -> list[str]:
    path = Path(os.environ.get("LOADTEST_QUESTIONS", str(DEFAULT_QUESTIONS)))
    out = []
    for line in path.read_text("utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            if row.get("category") != "chitchat" and not row.get("follow_up_of"):
                out.append(str(row["question"]))
    if not out:
        raise SystemExit(f"no questions in {path}")
    return out


QUESTIONS = _questions()
_LO, _HI = (float(x) for x in os.environ.get("LOADTEST_THINK_S", "20-60").split("-"))


def _fire(name: str, started: float, length: int, exc: Exception | None) -> None:
    events.request.fire(
        request_type="SSE",
        name=name,
        response_time=(time.perf_counter() - started) * 1000,
        response_length=length,
        exception=exc,
        context={},
    )


class ChatUser(HttpUser):
    """Signs in once, then asks questions with a think time between them."""

    wait_time = between(_LO, _HI)

    def on_start(self) -> None:
        """Log in (one session per simulated user)."""
        if os.environ.get("LOADTEST_INSECURE") == "1":
            self.client.verify = False
        r = self.client.post(
            "/api/auth/login",
            json={
                "username": os.environ["LOADTEST_USERNAME"],
                "password": os.environ["LOADTEST_PASSWORD"],
            },
            name="auth: login",
        )
        r.raise_for_status()
        self.client.headers["Authorization"] = f"Bearer {r.json()['access_token']}"

    @task
    def ask(self) -> None:
        """One question; time to the answer event is the measured value."""
        question = random.choice(QUESTIONS)
        t0 = time.perf_counter()
        got_answer = got_started = False
        error: Exception | None = None
        size = 0
        try:
            with self.client.post(
                "/api/chat",
                json={"question": question},
                stream=True,
                catch_response=True,
                name="chat: request",
                timeout=600,
            ) as resp:
                if resp.status_code != 200:
                    resp.failure(f"HTTP {resp.status_code}")
                    error = RuntimeError(f"HTTP {resp.status_code}")
                else:
                    event = ""
                    for raw in resp.iter_lines(decode_unicode=True):
                        if not raw:
                            continue
                        size += len(raw)
                        if raw.startswith("event:"):
                            event = raw[6:].strip()
                            continue
                        if not raw.startswith("data:"):
                            continue
                        data: Any = json.loads(raw[5:].strip() or "{}")
                        if event == "started" and not got_started:
                            got_started = True
                            _fire("chat: started", t0, 0, None)
                        elif event == "answer":
                            got_answer = True
                            empty = bool(data.get("error")) and not data.get("content")
                            _fire("chat: answer", t0, size,
                                  RuntimeError("empty answer") if empty else None)
                        elif event == "error":
                            error = RuntimeError(str(data.get("detail")))
                    resp.success()
        except Exception as exc:  # network errors, timeouts
            error = exc
        if not got_answer:
            _fire("chat: answer", t0, size, error or RuntimeError("stream ended without answer"))
