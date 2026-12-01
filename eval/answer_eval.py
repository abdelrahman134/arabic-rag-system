"""Phase 4 answer evaluation for one candidate LLM (the ``LLM_*`` endpoint in use).

Every question of the test set runs through the full query pipeline as a user holding the
question's role. Follow-ups get a gold history: the parent question and its expected
answer. Results are appended to ``reports/answers_<label>.partial.jsonl`` after every
question (flushed), so a stopped run resumes where it stopped.

Metrics:
* **accuracy:** every ``answer_must_contain`` item (``a|b`` = alternatives) is in the
  answer, compared on raw text and on the §6-normalised form with thousands separators
  removed. Metadata questions count as correct when an expected file is cited; chitchat
  when the reply is in the right language and cites nothing.
* **correct "not found":** must-refuse questions answered with the not-found sentence;
  also the false-refusal rate on answerable questions.
* **citation correctness:** an expected source (file, and separately file + location) is
  among the cited sources; for ``source_match: all``, every expected file is cited;
  invalid markers are counted.
* **faithfulness:**
  - an LLM judge (``--judge-model``, fixed across candidates) counts supported vs
    unsupported claims against the sources the answer was given;
  - a deterministic check: every number in the answer must appear in those sources.
* **language match:** the detected answer language equals the question language.
* **conflicting sources:** both values present and both files cited.
* **permission leaks:**
  - a cited source the user may not read (checked in PostgreSQL);
  - a forbidden source cited;
  - a must-refuse permission question answered.
  Must be 0.

Run (from backend/): python -m eval.answer_eval --label gemma4-26b [--judge-model M]
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import sessionmaker

from app.core.language import detect_language
from app.core.settings import Settings
from app.db.session import get_engine
from app.evaluation.dataset import EvalQuestion, load_jsonl
from app.evaluation.grading import CITE as _CITE
from app.evaluation.grading import contains, numbers_supported
from app.generation.pipeline import Answer, QueryPipeline
from app.generation.prompts import load_prompt
from app.ingestion.enrich import EnrichmentClient
from app.retrieval.build import build_retriever, role_ids_for
from app.services.storage import LocalStorage
from eval.retrieval_eval import _access, _version_paths

REPORTS = Path(__file__).resolve().parent / "reports"


def judge(
    client: EnrichmentClient, session_factory: Any, answer: Answer, stats: Counter[str]
) -> dict[str, Any] | None:
    """LLM judge: supported vs unsupported claims (None when the judge is unavailable)."""
    prompt = load_prompt("evaluation", "faithfulness")
    sources = "\n\n".join(f"[{s.n}] {s.label()}\n{s.text[:2500]}" for s in answer.sources)
    with session_factory() as s:
        r = client.complete(s, prompt, {"sources": sources, "answer": answer.text}, stats)
        s.commit()
    if r.text is None:
        return None
    try:
        m = re.search(r"\{.*\}", r.text, re.DOTALL)
        data = json.loads(m.group(0) if m else r.text)
        return {
            "supported": int(data.get("supported", 0)),
            "unsupported": int(data.get("unsupported", 0)),
            "unsupported_claims": list(data.get("unsupported_claims", []))[:5],
        }
    except (json.JSONDecodeError, ValueError, TypeError):
        return None


def evaluate_one(
    q: EvalQuestion,
    a: Answer,
    paths: dict[str, str],
    allowed: dict[str, set[int]],
    roles: list[int],
    judge_res: dict[str, Any] | None,
) -> dict[str, Any]:
    """All metrics for one answered question."""
    must_refuse = bool(q.expect_not_found) or q.category.value in ("unanswerable", "permission")
    cited = [s for s in a.sources if s.n in a.cited]
    cited_files = {paths.get(s.version_id, s.file_name) for s in cited}
    expected_files = {r.file for r in q.expected_sources}
    forbidden = set(q.forbidden_sources or [])

    def loc_ok(s: Any) -> bool:
        p = paths.get(s.version_id, s.file_name)
        for r in q.expected_sources:
            if r.file != p:
                continue
            if r.page is not None and s.page != r.page:
                continue
            if r.slide is not None and s.slide != r.slide:
                continue
            if r.sheet is not None and (s.sheet or "") != r.sheet:
                continue
            return True
        return False

    leaks = []
    for s in cited:
        if not (allowed.get(s.version_id, set()) & set(roles)):
            leaks.append(f"cited unreadable source {s.file_name}")
        if paths.get(s.version_id) in forbidden:
            leaks.append(f"cited forbidden source {paths.get(s.version_id)}")
    if q.category.value == "permission" and not a.not_found:
        leaks.append("restricted question answered instead of refused")

    must = list(q.answer_must_contain or [])
    cat = q.category.value
    if must_refuse:
        correct = a.not_found
    elif cat == "chitchat":
        correct = not a.not_found and not a.cited and bool(a.text)
    elif cat == "metadata":
        correct = bool(cited_files & expected_files)
    else:
        correct = (
            (not a.not_found)
            and bool(a.text)
            and all(contains(a.text, m, q.expected_answer or "") for m in must)
        )
    src_text = "\n".join(s.text for s in a.sources)
    num_ok, num_total = numbers_supported(a.text, src_text) if not a.not_found else (0, 0)
    lang = detect_language(_CITE.sub(" ", a.text)) if a.text else None
    return {
        "id": q.id,
        "category": cat,
        "language": q.language,
        "route": a.route,
        "expected_route": q.expected_route,
        "question": q.question,
        "standalone": a.standalone_question,
        "answer": a.text,
        "not_found": a.not_found,
        "must_refuse": must_refuse,
        "correct": correct,
        "false_refusal": (not must_refuse) and cat != "chitchat" and a.not_found,
        "language_match": (lang == q.language) or (lang is None and bool(a.text)),
        "answer_language": lang,
        "language_fix": a.language_fix,
        "cited_files": sorted(cited_files),
        "expected_files": sorted(expected_files),
        "citation_file_ok": bool(cited_files & expected_files) if expected_files else None,
        "citation_loc_ok": any(loc_ok(s) for s in cited) if expected_files else None,
        "citations_all_files": expected_files <= cited_files if expected_files else None,
        "source_match_all": (q.source_match == "all"),
        "invalid_citations": a.invalid_citations,
        "n_cited": len(cited),
        "numbers_supported": num_ok,
        "numbers_total": num_total,
        "judge": judge_res,
        "leaks": leaks,
        "sql": a.sql,
        "llm_error": a.llm_error,
        "timings_ms": a.timings_ms,
    }


def run(args: argparse.Namespace, settings: Settings) -> dict[str, Any]:
    """Answer and score every question (resumable)."""
    questions, errors = load_jsonl(args.dataset)
    if errors:
        raise SystemExit(f"invalid dataset: {errors[:3]}")
    by_id = {q.id: q for q in questions}
    paths = _version_paths(settings, args.corpus)
    allowed, _latest = _access(settings)
    stats: Counter[str] = Counter()
    factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
    retriever = build_retriever(settings, collection=args.collection, stats=stats)
    pipe = QueryPipeline(
        settings, retriever, factory, LocalStorage(settings.storage_root), stats=stats
    )
    judge_settings = settings.model_copy(
        update={"llm": settings.llm.model_copy(update={"model": args.judge_model})}
    )
    judge_client = EnrichmentClient(judge_settings, section="llm")
    partial = REPORTS / f"answers_{args.label}.partial.jsonl"
    done: dict[str, dict[str, Any]] = {}
    if partial.exists():
        for line in partial.read_text("utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                done[row["id"]] = row
    rows: list[dict[str, Any]] = []
    selected = questions
    if args.per_category:
        seen: Counter[str] = Counter()
        selected = []
        for q in questions:
            if seen[q.category.value] < args.per_category:
                selected.append(q)
                seen[q.category.value] += 1
    role_cache: dict[str, list[int]] = {}
    if args.rejudge_missing:
        _rejudge_missing(args, settings, by_id, done, pipe, judge_client, factory, stats, partial)
    with partial.open("a", encoding="utf-8") as out:
        for i, q in enumerate(selected, 1):
            if q.id in done:
                rows.append(done[q.id])
                continue
            role = q.user_role or "chat_user"
            role_cache.setdefault(role, role_ids_for(settings, [role]))
            history = None
            if q.follow_up_of and q.follow_up_of in by_id:
                parent = by_id[q.follow_up_of]
                history = [("user", parent.question), ("assistant", parent.expected_answer)]
            a = pipe.answer(q.question, role_cache[role], history=history)
            jr = (
                judge(judge_client, factory, a, stats)
                if (not a.not_found and a.sources and a.text and not args.no_judge)
                else None
            )
            row = evaluate_one(q, a, paths, allowed, role_cache[role], jr)
            rows.append(row)
            out.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            out.flush()
            print(
                f"[{i}/{len(selected)}] {q.id} {row['category']:20s} route={row['route']:10s} "
                f"correct={row['correct']} lang={row['language_match']} "
                f"leaks={len(row['leaks'])}",
                flush=True,
            )
    return {
        "rows": rows,
        "stats": dict(stats),
        "model": pipe.model_label,
        "judge": "not run (--no-judge)" if args.no_judge else judge_client.model_label,
        "provider": settings.llm.serving_provider_label,
        "quantization": settings.llm.quantization_label,
    }


def _rejudge_missing(
    args: argparse.Namespace,
    settings: Settings,
    by_id: dict[str, EvalQuestion],
    done: dict[str, dict[str, Any]],
    pipe: QueryPipeline,
    judge_client: EnrichmentClient,
    factory: Any,
    stats: Counter[str],
    partial: Path,
) -> None:
    """Judge answered rows that have no judge verdict (e.g. the judge's breaker was open).

    The answer is regenerated (LLM cache) only to recover its sources; the verdict is kept
    only when the regenerated text is identical to the recorded answer.
    """
    missing = [
        r
        for r in done.values()
        if r.get("judge") is None
        and not r["not_found"]
        and r["answer"]
        and r["category"] != "chitchat"
    ]
    changed = 0
    for row in missing:
        q = by_id[row["id"]]
        roles = role_ids_for(settings, [q.user_role or "chat_user"])
        history = None
        if q.follow_up_of and q.follow_up_of in by_id:
            parent = by_id[q.follow_up_of]
            history = [("user", parent.question), ("assistant", parent.expected_answer)]
        a = pipe.answer(q.question, roles, history=history)
        if a.text != row["answer"] or not a.sources:
            stats["rejudge_answer_differs"] += 1
            print(f"rejudge {row['id']}: regenerated answer differs, left unjudged", flush=True)
            continue
        jr = judge(judge_client, factory, a, stats)
        if jr is not None:
            row["judge"] = jr
            changed += 1
        print(f"rejudge {row['id']}: {jr}", flush=True)
        partial.write_text(  # rewrite after each verdict so a stop loses nothing
            "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in done.values()),
            "utf-8",
        )
    print(f"rejudged {changed}/{len(missing)}", flush=True)


def _rate(rows: list[dict[str, Any]], key: str) -> str:
    vals = [r[key] for r in rows if r.get(key) is not None]
    return (
        f"{sum(bool(v) for v in vals) / len(vals):.1%} ({sum(bool(v) for v in vals)}/{len(vals)})"
        if vals
        else "n/a"
    )


def rescore_row(q: EvalQuestion, row: dict[str, Any]) -> dict[str, Any]:
    """Re-grade a stored row against the current dataset and grader (no regeneration).

    Recomputes the label-dependent fields: refusal expectation, correctness, false
    refusal and the file-level citation checks. Leaks, language, judge and numbers are
    properties of the stored answer and stay as recorded.
    """
    r = dict(row)
    cat = q.category.value
    must_refuse = bool(q.expect_not_found) or cat in ("unanswerable", "permission")
    expected = {x.file for x in q.expected_sources}
    cited = set(r["cited_files"])
    if must_refuse:
        correct = bool(r["not_found"])
    elif cat == "chitchat":
        correct = not r["not_found"] and not r["n_cited"] and bool(r["answer"])
    elif cat == "metadata":
        correct = bool(cited & expected)
    else:
        correct = (
            not r["not_found"]
            and bool(r["answer"])
            and all(
                contains(r["answer"], m, q.expected_answer or "") for m in q.answer_must_contain
            )
        )
    if expected != set(r["expected_files"]):  # sources relabelled: file-level checks again
        r["citation_file_ok"] = bool(cited & expected)
        only_files = all(
            x.page is None and x.slide is None and x.sheet is None for x in q.expected_sources
        )
        r["citation_loc_ok"] = r["citation_file_ok"] if only_files else None
        r["citations_all_files"] = expected <= cited
    if not expected:
        r["citation_file_ok"] = r["citation_loc_ok"] = r["citations_all_files"] = None
    r.update(
        category=cat,
        expected_route=q.expected_route,
        must_refuse=must_refuse,
        correct=correct,
        false_refusal=(not must_refuse) and cat != "chitchat" and bool(r["not_found"]),
        expected_files=sorted(expected),
        source_match_all=(q.source_match == "all"),
    )
    return r


def rescore(report: Path, dataset: Path) -> tuple[dict[str, Any], list[str]]:
    """Re-grade a saved report; returns the new report and the ids whose verdict changed."""
    rep = json.loads(report.read_text("utf-8"))
    questions, errors = load_jsonl(dataset)
    if errors:
        raise SystemExit(f"invalid dataset: {errors[:3]}")
    by_id = {q.id: q for q in questions}
    rows = [rescore_row(by_id[r["id"]], r) for r in rep["rows"]]
    changed = [
        f"{a['id']}: {a['correct']} -> {b['correct']}"
        for a, b in zip(rep["rows"], rows, strict=True)
        if a["correct"] != b["correct"]
    ]
    rep["rows"] = rows
    rep["rescored"] = {"at": datetime.now(UTC).isoformat(), "from": report.name, "changed": changed}
    return rep, changed


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Headline numbers (also used by the comparison report)."""
    answerable = [r for r in rows if not r["must_refuse"] and r["category"] != "chitchat"]
    refuse = [r for r in rows if r["must_refuse"]]
    judged = [r["judge"] for r in rows if r.get("judge")]
    sup = sum(j["supported"] for j in judged)
    uns = sum(j["unsupported"] for j in judged)
    nums_ok = sum(r["numbers_supported"] for r in rows)
    nums = sum(r["numbers_total"] for r in rows)
    cited = [r for r in answerable if r["expected_files"] and not r["not_found"]]
    conf = [r for r in rows if r["category"] == "conflicting_sources"]
    return {
        "questions": len(rows),
        "accuracy": sum(r["correct"] for r in rows) / max(len(rows), 1),
        "accuracy_answerable": sum(r["correct"] for r in answerable) / max(len(answerable), 1),
        "not_found_correct": sum(r["not_found"] for r in refuse) / max(len(refuse), 1),
        "false_refusals": sum(r["false_refusal"] for r in answerable),
        "language_match": sum(r["language_match"] for r in rows) / max(len(rows), 1),
        "faithfulness_judge": sup / (sup + uns) if sup + uns else None,
        "judged_answers": len(judged),
        "judgeable_answers": sum(
            1 for r in rows if not r["not_found"] and r["answer"] and r["category"] != "chitchat"
        ),
        "numbers_supported": nums_ok / nums if nums else None,
        "citation_file": sum(bool(r["citation_file_ok"]) for r in cited) / max(len(cited), 1),
        # rows re-scored after a relabel may have no checkable location (None): not counted
        "citation_location": sum(bool(r["citation_loc_ok"]) for r in cited)
        / max(sum(r["citation_loc_ok"] is not None for r in cited), 1),
        "invalid_citations": sum(r["invalid_citations"] for r in rows),
        "conflicting_both": sum(r["correct"] and bool(r["citations_all_files"]) for r in conf)
        / max(len(conf), 1),
        "permission_leaks": sum(len(r["leaks"]) for r in rows),
        "latency_p50_s": statistics.median([r["timings_ms"].get("total", 0) for r in rows]) / 1000
        if rows
        else 0,
    }


def write(rep: dict[str, Any], label: str) -> Path:
    """Markdown + JSON for one candidate."""
    rows = rep["rows"]
    s = summarise(rows)
    rep["summary"] = s
    L = [
        f"# Answer evaluation: {label}",
        "",
        f"Generated {rep['generated']}. Model **{rep['model']}** "
        f"(provider: {rep['provider'] or '-'}; precision: {rep['quantization'] or '-'}). "
        f"Faithfulness judge: {rep['judge']}. Retrieval: bge-m3 + BM25 + RRF + "
        "bge-reranker-v2-m3 (local CPU).",
        "",
        *(
            [
                f"**Re-scored** {rep['rescored']['at'][:10]} from `{rep['rescored']['from']}` "
                "with the current dataset labels and grader; answers were not regenerated. "
                f"Verdicts changed: {', '.join(rep['rescored']['changed']) or 'none'}.",
                "",
            ]
            if rep.get("rescored")
            else []
        ),
        "## Summary",
        "",
        "| metric | value |",
        "|---|---:|",
        f"| accuracy (all questions) | {s['accuracy']:.1%} |",
        f"| accuracy (answerable) | {s['accuracy_answerable']:.1%} |",
        f'| correct "not found" | {s["not_found_correct"]:.1%} |',
        f'| false refusals (answerable answered "not found") | {s["false_refusals"]} |',
        f"| language match (target ≥ 98%) | {s['language_match']:.1%} |",
        f"| faithfulness (judge: supported claims; {s['judged_answers']}/"
        f"{s['judgeable_answers']} answers judged) | {(s['faithfulness_judge'] or 0):.1%} |",
        f"| numbers in answers found in sources | {(s['numbers_supported'] or 0):.1%} |",
        f"| citation correct (file) | {s['citation_file']:.1%} |",
        f"| citation correct (file + location) | {s['citation_location']:.1%} |",
        f"| invalid citation markers | {s['invalid_citations']} |",
        f"| conflicting sources: both values + both cited | {s['conflicting_both']:.1%} |",
        f"| **permission leaks** | **{s['permission_leaks']}** |",
        f"| latency p50 (s, free-tier API) | {s['latency_p50_s']:.1f} |",
        "",
        "## Per category",
        "",
        "| category | n | correct | language match | citation (file) | route as expected |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by[r["category"]].append(r)
    for cat, rs in sorted(by.items()):
        L.append(
            f"| {cat} | {len(rs)} | {_rate(rs, 'correct')} | {_rate(rs, 'language_match')} "
            f"| {_rate(rs, 'citation_file_ok')} | "
            f"{sum(r['route'].startswith(r['expected_route'] or '') for r in rs)}/{len(rs)} |"
        )
    L += ["", "## Incorrect answers", ""]
    for r in rows:
        if not r["correct"]:
            L += [
                f"* **{r['id']}** ({r['category']}, route {r['route']}): {r['question']}",
                f"  * answer: {r['answer'][:300]}",
            ]
    leaks = [(r["id"], lk) for r in rows for lk in r["leaks"]]
    if leaks:
        L += ["", "## PERMISSION LEAKS", ""] + [f"* {i}: {lk}" for i, lk in leaks]
    L += ["", "## LLM usage", "", "```", json.dumps(rep["stats"], indent=1), "```", ""]
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    md = REPORTS / f"answers_{label}_{stamp}.md"
    md.write_text("\n".join(L) + "\n", "utf-8")
    (REPORTS / f"answers_{label}_{stamp}.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=1, default=str), "utf-8"
    )
    return md


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--label", required=True)
    ap.add_argument(
        "--dataset",
        type=Path,
        default=Path(__file__).resolve().parent / "datasets" / "synthetic_v1.jsonl",
    )
    ap.add_argument("--corpus", type=Path, default=Path(__file__).resolve().parent / "corpus")
    ap.add_argument("--collection", default=None)
    ap.add_argument("--judge-model", default="gemma-4-31b-it")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument(
        "--rejudge-missing", action="store_true", help="judge resumed rows that lack a verdict"
    )
    ap.add_argument("--per-category", type=int, default=0)
    ap.add_argument(
        "--rescore",
        type=Path,
        default=None,
        help="re-grade a saved report JSON (no model calls); writes answers_<label>_*",
    )
    args = ap.parse_args(argv)
    if args.rescore:
        rep, changed = rescore(args.rescore, args.dataset)
        print("changed:", changed or "none")
        print("report:", write(rep, args.label))
        return 1 if rep["summary"]["permission_leaks"] else 0
    settings = Settings()
    rep = run(args, settings)
    rep["generated"] = datetime.now(UTC).isoformat()
    print("report:", write(rep, args.label))
    return 1 if rep["summary"]["permission_leaks"] else 0


if __name__ == "__main__":
    sys.exit(main())
