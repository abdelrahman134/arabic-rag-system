"""Answer time with several users at once, inside the application container (numbers only).

    python -m eval.phase34.load --questions q.jsonl --users 1,10,50 --seconds 180 --out load.json

Every user asks, waits ``--think`` seconds, asks again. At most ``--inflight`` answers run at
once, like the chat API; waiting in line counts as answer time. No question or answer is stored.
"""

from __future__ import annotations

import argparse
import json
import random
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any


def pct(v: list[float], p: float) -> float | None:
    v = sorted(v)
    return round(v[min(len(v) - 1, int(p * len(v)))], 2) if v else None


def drive(
    answer: Callable[[str], Any], questions: list[str], users: int, seconds: float,
    inflight: int, think: float,
) -> dict[str, Any]:  # fmt: skip
    """One level of load."""
    gate, lock = threading.Semaphore(inflight), threading.Lock()
    times: list[float] = []
    errors: list[str] = []
    end = time.monotonic() + seconds

    def user(n: int) -> None:
        rnd = random.Random(n)
        time.sleep(rnd.random() * min(think, seconds / 4))
        while time.monotonic() < end:
            q, t0 = rnd.choice(questions), time.monotonic()
            try:
                with gate:
                    a = answer(q)
                bad = getattr(a, "error", None)
                with lock:
                    if bad:
                        errors.append(str(bad)[:60])
                    else:
                        times.append(time.monotonic() - t0)
            except Exception as exc:
                with lock:
                    errors.append(type(exc).__name__)
            time.sleep(think * (0.5 + rnd.random()))

    ts = [threading.Thread(target=user, args=(i,)) for i in range(users)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return {
        "users": users, "answers": len(times), "errors": len(errors),
        "error_kinds": sorted(set(errors)), "p50_s": pct(times, 0.5), "p95_s": pct(times, 0.95),
    }  # fmt: skip


def metrics(url: str) -> dict[str, float]:
    """Cache figures of vLLM, when it answers."""
    try:
        with urllib.request.urlopen(url, timeout=5) as r:  # noqa: S310 - internal address
            text = r.read().decode()
    except OSError:
        return {}
    out: dict[str, float] = {}
    for line in text.splitlines():
        if line.startswith("vllm:") and " " in line:
            name = line[5:].split("{")[0].split(" ")[0]
            if name in ("kv_cache_usage_perc", "gpu_cache_usage_perc", "num_preemptions_total",
                        "prefix_cache_queries_total", "prefix_cache_hits_total"):  # fmt: skip
                out[name] = out.get(name, 0.0) + float(line.rsplit(" ", 1)[1])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--questions", type=Path, required=True)
    ap.add_argument("--users", default="1,10,50")
    ap.add_argument("--seconds", type=float, default=180)
    ap.add_argument("--think", type=float, default=20)
    ap.add_argument("--inflight", type=int, default=0, help="default: the application's setting")
    ap.add_argument("--role", default="chat_user")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()

    from app.core.settings import get_settings
    from app.db.session import get_engine
    from app.generation.pipeline import QueryPipeline
    from app.retrieval.build import build_retriever, role_ids_for
    from app.services.storage import LocalStorage
    from sqlalchemy.orm import sessionmaker

    s = get_settings()
    qs = [json.loads(x)["question"] for x in a.questions.read_text("utf-8").splitlines() if x]
    pipe = QueryPipeline(
        s, build_retriever(s), sessionmaker(bind=get_engine(s), expire_on_commit=False),
        LocalStorage(s.storage_root),
    )  # fmt: skip
    roles = role_ids_for(s, [a.role])
    pipe.answer(qs[0], roles)  # loads the models
    url = str(s.llm.base_url).split("/v1")[0] + "/metrics"
    peak: dict[str, float] = {}
    stop = threading.Event()

    def watch() -> None:
        while not stop.wait(2):
            for k, v in metrics(url).items():
                peak[k] = max(peak.get(k, 0.0), v)

    w = threading.Thread(target=watch)
    w.start()
    inflight = a.inflight or s.concurrency.chat_max_inflight
    levels = [
        drive(lambda q: pipe.answer(q, roles), qs, int(u), a.seconds, inflight, a.think)
        for u in a.users.split(",")
    ]
    stop.set()
    w.join()
    out = {"levels": levels, "inflight": inflight, "llm": peak}
    a.out.write_text(json.dumps(out, indent=1), "utf-8")
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
