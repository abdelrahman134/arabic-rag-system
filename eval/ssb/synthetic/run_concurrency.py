"""Many vessel questions at once, by users with and without access (no LLM needed).

Questions are worded exactly like verified examples, so the whole path runs except the LLM:
session, permission filter, DuckDB, wording. Every parallel answer must equal the answer
given one at a time, and a user without access must never get a number or a vessel name.

    python -m eval.ssb.synthetic.run_concurrency --threads 16 --questions 200
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

OUT = Path(__file__).resolve().parents[2] / "reports/phase33/concurrency.json"


class NoLLM:
    """Not reachable. Only a user who may not see the vessel names gets this far."""

    model_label = "none"

    def complete(self, *_: Any, **__: Any) -> Any:
        return SimpleNamespace(text=None, error="none")


class NoEmbedder:
    name = "none"

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--threads", type=int, default=16)
    ap.add_argument("--questions", type=int, default=200)
    ap.add_argument("--without", default="", help="role without SSB access (default: no role)")
    a = ap.parse_args()

    from sqlalchemy.orm import sessionmaker

    from app.core.settings import get_settings
    from app.db.session import get_engine
    from app.generation.pipeline import Answer, QueryPipeline
    from app.retrieval.build import role_ids_for
    from app.services.storage import LocalStorage
    from app.understanding.examples import load

    s = get_settings()
    pipe = QueryPipeline(
        s,
        SimpleNamespace(embedder=NoEmbedder()),  # type: ignore[arg-type]
        sessionmaker(bind=get_engine(s), expire_on_commit=False),
        LocalStorage(s.storage_root),
        llm=NoLLM(),  # type: ignore[arg-type]
    )
    pipe._fact = lambda q, st, lang, *_: Answer(q, st, lang, "fact", "(documents)", False, [], [])  # type: ignore[method-assign]
    users = [role_ids_for(s, ["chat_user"]), role_ids_for(s, [a.without]) if a.without else []]
    bank = [e.question for e in load() if e.meaning.get("domain") == "vessel_data"]
    step = max(1, len(bank) // (a.questions // 2))
    asked = [(q, u) for q in bank[::step][: a.questions // 2] for u in (0, 1)]

    def ask(job: tuple[str, int]) -> tuple[str, float]:
        t = time.perf_counter()
        return pipe.answer(job[0], users[job[1]]).text, time.perf_counter() - t

    alone = [ask(j)[0] for j in asked]
    start = time.perf_counter()
    with ThreadPoolExecutor(a.threads) as ex:
        together = list(ex.map(ask, asked))
    wall = time.perf_counter() - start
    ms = sorted(t * 1000 for _, t in together)
    # Only cited answers hold data; "which vessel do you mean?" is the same for everybody.
    allowed = {t for t, (_, u) in zip(alone, asked, strict=True) if u == 0 and "[1]" in t}
    out = {
        "questions": len(asked),
        "threads": a.threads,
        "different_from_sequential": sum(
            x != y for x, (y, _) in zip(alone, together, strict=True)
        ),
        "leaks": sum(
            u == 1 and (t in allowed or "[1]" in t)
            for (_, u), (t, _) in zip(asked, together, strict=True)
        ),
        "median_ms": round(statistics.median(ms)),
        "p95_ms": round(ms[int(0.95 * (len(ms) - 1))]),
        "per_second": round(len(asked) / wall, 1),
    }
    print(json.dumps(out, indent=1))
    for (q, u), (t, _) in zip(asked, together, strict=True):
        if u == 1 and (t in allowed or "[1]" in t):
            print("LEAK?", q, "=>", t[:300])
    print("no access:", sorted({t for (_, u), (t, _) in zip(asked, together, strict=True) if u})[:4])
    OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return int(bool(out["different_from_sequential"] or out["leaks"]))


if __name__ == "__main__":
    raise SystemExit(main())
