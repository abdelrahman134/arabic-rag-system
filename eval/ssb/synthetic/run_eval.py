"""Run the paraphrase sets through the real query pipeline and score every answer.

Resumable: finished questions are read back from ``--out`` (JSONL) and skipped.

    PYTHONPATH=backend:. python -m eval.ssb.synthetic.run_eval --split dev \
        --out eval/reports/phase33/baseline_dev.jsonl --label "old system, no LLM"

``--no-llm`` turns every LLM call into "unavailable" (deterministic, no quota); questions that
then have no answer are reported as ``needs_llm`` and count as not correct.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any

import yaml

from eval.ssb.synthetic import scoring
from eval.ssb.synthetic import truth as T

HERE = Path(__file__).parent
PHASE34 = HERE.parents[1] / "phase34"


class NoLLM:
    """Stand-in client: every completion is unavailable."""

    model_label = "none"

    def complete(self, *_: Any, **__: Any) -> Any:
        from app.ingestion.enrich import EnrichResult

        return EnrichResult(None, "skipped_unavailable", "disabled for this run")


def items(split: str) -> list[dict[str, Any]]:
    """Flat question list: one row per wording."""
    if split.startswith("followups"):
        part = split.partition("-")[2]
        rows = yaml.safe_load((HERE / "followups.yaml").read_text(encoding="utf-8"))
        return [
            {
                "id": r["id"],
                "lang": r["lang"],
                "i": 0,
                "q": r["then"],
                "first": r["first"],
                "m": r["m"],
                "truth": T.compute(r["truth"]),
            }
            for r in rows
            if not part or r["split"] == part
        ]
    if split == "conversations":
        rows = yaml.safe_load((PHASE34 / "conversations.yaml").read_text(encoding="utf-8"))
        return [
            {"id": r["id"], "lang": r["lang"], "i": 0, "q": r.get("then") or r["first"], "m": {}}
            | ({"first": r["first"]} if r.get("then") else {})
            | {"truth": T.together([T.compute(x) for x in r["truth"]])}
            for r in rows
        ]
    if split in ("twopart-dev", "twopart-new"):
        rows = yaml.safe_load((PHASE34 / "two_part.yaml").read_text(encoding="utf-8"))
        return [
            {"id": r["id"], "lang": r["lang"], "i": 0, "q": r["q"], "m": {}}
            | {"truth": T.together([T.compute(x) for x in r["truth"]])}
            for r in rows
            if r["split"] == split.partition("-")[2]
        ]
    if split == "dev_all":  # everything that was read before Phase 34
        a, b = items("dev"), items("heldout")
        both = [x for x in a + b if x["m"].get("domain") != "documents"]
        return sorted(both, key=lambda x: x["i"])
    file = PHASE34 / f"{split}.yaml" if split.startswith("ssb_") else HERE / f"meanings_{split}.yaml"
    if split in ("dev34b", "ssb_heldout2"):
        file = PHASE34.parent / "phase34b" / f"{split}.yaml"
    rows = yaml.safe_load(file.read_text(encoding="utf-8"))
    return [
        {"id": r["id"], "lang": lang, "i": i, "q": q, "m": r.get("m") or {}, "truth": T.compute(r["truth"])}
        for i in range(max(len(r["en"]) for r in rows))
        for r in rows
        for lang in ("en", "ar")
        for q in r[lang][i : i + 1]
    ]


def answer_language(text: str) -> str:
    """Script of the words that are not names, codes or citations."""
    ar = len(re.findall(r"[\u0600-\u06ff]{2,}", text))
    en = len([w for w in re.findall(r"[A-Za-z]{2,}", text) if not w.isupper()])
    return "ar" if ar >= max(1, en) else "en"


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--split", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--label", default="")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument(
        "--no-rerank",
        action="store_true",
        help="skip the CPU reranker; only fair with --no-llm, where document answers fail anyway",
    )
    ap.add_argument("--vote", action="store_true", help="three readings when unsure")
    ap.add_argument("--domain", choices=["ssb", "documents"])
    ap.add_argument("--every", type=int, default=1, help="keep every n-th question (stratified)")
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--rescore", action="store_true", help="only re-score saved answers")
    ap.add_argument("--max-seconds", type=float, default=0)
    args = ap.parse_args(argv)

    todo = items(args.split)
    if args.domain:
        want = args.domain == "documents"
        todo = [x for x in todo if (x["m"].get("domain") == "documents") == want]
    todo = todo[:: args.every]
    k, n = map(int, args.shard.split("/"))
    todo = todo[k::n]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    done: dict[tuple[str, str, int], dict[str, Any]] = {}
    if args.out.exists():
        for line in args.out.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            done[(r["id"], r["lang"], r["i"])] = r

    left = [x for x in todo if (x["id"], x["lang"], x["i"]) not in done]
    if left and not args.rescore:
        from app.core.settings import get_settings
        from app.db.session import get_engine
        from app.generation.pipeline import QueryPipeline
        from app.retrieval.build import build_retriever, role_ids_for
        from app.services.storage import LocalStorage
        from sqlalchemy.orm import sessionmaker

        s = get_settings()
        pipe = QueryPipeline(
            s,
            build_retriever(s, translate=not args.no_llm),
            sessionmaker(bind=get_engine(s), expire_on_commit=False),
            LocalStorage(s.storage_root),
            llm=NoLLM() if args.no_llm else None,  # type: ignore[arg-type]
        )
        if args.no_rerank:
            pipe.retriever.reranker = None
        roles = role_ids_for(s, ["chat_user"])
        pipe.understanding().parser.vote = args.vote
        if args.split.startswith(("dev", "heldout")):
            # The example bank holds the development questions: hide the asked group.
            group = {x["q"]: x["id"] for x in todo}
            pipe.understanding().skip = group.get
        if not args.no_llm:
            ask_llm = pipe.understanding().parser.complete

            def must_answer(*a: Any) -> str:
                """An outage must stop the run, not be recorded as wrong answers."""
                text = ask_llm(*a)
                if text is None:
                    raise SystemExit("LLM unavailable; run again to continue from here")
                return text

            pipe.understanding().parser.complete = must_answer
        start = time.time()
        with args.out.open("a", encoding="utf-8") as f:
            for x in left:
                if args.max_seconds and time.time() - start > args.max_seconds:
                    break
                hist = None
                if x.get("first"):
                    a0 = pipe.answer(x["first"], roles)
                    hist = [("user", x["first"]), ("assistant", a0.text)]
                t0 = time.perf_counter()
                a = pipe.answer(x["q"], roles, history=hist)
                row = {k2: x[k2] for k2 in ("id", "lang", "i", "q")} | {
                    "text": a.text,
                    "route": a.route,
                    "answer_state": a.answer_state,
                    "not_found": a.not_found,
                    "error": getattr(a, "error", None),
                    "files": [r.file_name for r in a.sources if r.n in a.cited],
                    "lane": "structured" if any(r.kind == "sql" for r in a.sources) else "text",
                    "ms": round((time.perf_counter() - t0) * 1000),
                    "meaning": getattr(a, "meaning", None),
                }
                done[(x["id"], x["lang"], x["i"])] = row
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                f.flush()

    rows = []
    for x in todo:
        r = done.get((x["id"], x["lang"], x["i"]))
        if r is None:
            continue
        sc = scoring.score(x["truth"], r["text"], files=r["files"])
        r = r | sc | {"state": x["truth"]["state"], "answer_lang": answer_language(r["text"])}
        r["refused"] = not sc["correct"] and (
            r["not_found"] or str(r["answer_state"] or "") in REFUSALS
        )
        if r.get("meaning") and x["m"]:
            from eval.ssb.synthetic.meaning_match import same_meaning

            r["meaning_ok"] = same_meaning(x["m"], r["meaning"])
        rows.append(r)
    out = {
        "label": args.label,
        "split": args.split,
        "done": len(rows),
        "of": len(todo),
        **scoring.summarize(rows),
    }
    args.out.with_suffix(".summary.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    args.out.with_suffix(".failures.jsonl").write_text(
        "".join(
            json.dumps(
                {k2: r[k2] for k2 in ("id", "lang", "i", "q", "missing", "route")}
                | {"text": r["text"][:300]},
                ensure_ascii=False,
            )
            + "\n"
            for r in rows
            if not r["correct"]
        ),
        encoding="utf-8",
    )
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


REFUSALS = {
    "NOT_FOUND",
    "NO_MATCH",
    "CLARIFICATION_NEEDED",
    "MISSING_INPUT",
    "OUT_OF_COVERAGE",
    "NOT_INGESTED",
    "clarification_needed",
    "missing_input",
    "no_match",
    "not_found",
    "not_retrieved",
    "not_permitted",
    "out_of_coverage",
}

if __name__ == "__main__":
    raise SystemExit(main())
