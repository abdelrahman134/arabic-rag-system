"""Document questions through the whole pipeline: right answers, right "not found", verifier.

    python -m eval.phase34.run_docs run --out eval/reports/phase34/docs_new.jsonl
    python -m eval.phase34.run_docs report --out eval/reports/phase34/docs_new.jsonl

Resumable. First every question once in the first wording, half of them unanswerable, so a run
that is stopped early still covers both languages evenly. The verifier (built, only observing)
is applied afterwards to a copy of every answer: would ``enforce`` have helped?
"""

from __future__ import annotations

import argparse
import copy
import json
import time
from itertools import chain, zip_longest
from pathlib import Path
from typing import Any

from eval import stats
from eval.phase34.doc_sets import holds, load_rows, questions


def order() -> list[dict[str, Any]]:
    qs = questions()
    pairs = {}
    for x in qs:
        pairs.setdefault((x["i"], bool(x["contains"]), x["id"]), []).append(x)
    ans = [v for k, v in pairs.items() if k[1] and k[0] == 0]
    none = [v for k, v in pairs.items() if not k[1]]
    more = [v for k, v in pairs.items() if k[1] and k[0] > 0]
    mixed = [p for two in zip_longest(ans, none) for p in two if p]
    return list(chain.from_iterable(mixed + more))


def run(out: Path, max_seconds: float) -> None:
    from app.core.settings import get_settings
    from app.db.session import get_engine
    from app.generation.pipeline import QueryPipeline
    try:
        from app.generation.finish import apply_verification
    except ImportError:  # the Phase 33 code, measured for comparison
        from app.generation.pipeline import apply_verification
    from app.retrieval.build import build_retriever, role_ids_for
    from app.services.storage import LocalStorage
    from sqlalchemy.orm import sessionmaker

    s = get_settings()
    pipe = QueryPipeline(
        s, build_retriever(s), sessionmaker(bind=get_engine(s), expire_on_commit=False),
        LocalStorage(s.storage_root),
    )  # fmt: skip
    roles = role_ids_for(s, ["chat_user"])
    done = {(r["id"], r["lang"], r["i"]) for r in load_rows(out)}
    start = time.time()
    for x in order():
        if (x["id"], x["lang"], x["i"]) in done:
            continue
        if max_seconds and time.time() - start > max_seconds:
            break
        t0 = time.perf_counter()
        a = pipe.answer(x["q"], roles)
        if a.llm_error:
            raise SystemExit(f"LLM unavailable ({a.llm_error}); run again to continue")
        v = apply_verification(copy.deepcopy(a), x["q"], "enforce")
        row = {k: x[k] for k in ("id", "lang", "i", "q", "split")} | {
            "s": round(time.perf_counter() - t0, 1), "route": a.route, "text": a.text,
            "not_found": a.not_found, "state": a.answer_state, "meaning": a.meaning,
            "sources": [[r.file_name, r.n in a.cited, holds(r.text, x["contains"])]
                        for r in a.sources],
            "best": max((c.get("score") or 0 for c in a.retrieval_candidates), default=None),
            "enforced": [v.text, v.not_found],
        }  # fmt: skip
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def verdict(r: dict[str, Any], x: dict[str, Any], enforced: bool = False) -> bool:
    text, none = r["enforced"] if enforced else (r["text"], r["not_found"])
    if not x["contains"]:
        return bool(none)
    return not none and holds(text, x["contains"])


def why(r: dict[str, Any], x: dict[str, Any]) -> str:
    """First reason that explains a wrong answer to an answerable question."""
    if r["route"] not in ("fact", "list", "compare", "document", "documents", "table"):
        return f"read as {r['route']}"
    if any(ok and f in x["files"] for f, _, ok in r["sources"]):
        return "wrong answer from the right text"
    if r["not_found"]:
        return "not found"
    return "right text not shown to the model"


def report(out: Path) -> None:
    from collections import Counter

    qs = {(x["id"], x["lang"], x["i"]): x for x in questions()}
    rows = [(r, qs[(r["id"], r["lang"], r["i"])]) for r in load_rows(out)]
    res: dict[str, Any] = {}
    for lang in ("en", "ar"):
        for name, want in (("answerable", True), ("unanswerable", False)):
            mine = [(r, x) for r, x in rows if r["lang"] == lang and bool(x["contains"]) == want]
            res[f"{lang} {name}"] = {
                "n": len(mine),
                "right": stats.interval([(x["id"], verdict(r, x)) for r, x in mine]),
                "with verifier": stats.interval([(x["id"], verdict(r, x, True)) for r, x in mine]),
                "verifier fixed": sum(verdict(r, x, True) > verdict(r, x) for r, x in mine),
                "verifier broke": sum(verdict(r, x, True) < verdict(r, x) for r, x in mine),
                "why": Counter(why(r, x) for r, x in mine if want and not verdict(r, x)),
                "p50_s": sorted(r["s"] for r, _ in mine)[len(mine) // 2] if mine else None,
            }
    for k, v in res.items():
        print(k, json.dumps(v))
    out.with_suffix(".json").write_text(json.dumps(res, indent=1), "utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["run", "report"])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--max-seconds", type=float, default=0)
    a = ap.parse_args()
    run(a.out, a.max_seconds) if a.step == "run" else report(a.out)
