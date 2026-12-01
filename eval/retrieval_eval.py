"""Phase 3 retrieval evaluation: hit@5, MRR, source recall, permission leaks, latency.

For every test question with expected sources (chitchat excluded), retrieval runs as a
user holding the question's ``user_role`` (default ``chat_user``). Follow-up questions use
their ``standalone_question``: condensing is part of Phase 4, so retrieval is measured
on the condensed form.

* **hit@5:** an expected source (file + page/slide/sheet/section/lines) is among the top
  5 reranked hits. A file-level variant ignores the location.
* **MRR@10** over the reranked list (all candidates, before the threshold).
* **Source recall@k:** share of expected sources in the top k (matters for compare).
* **Threshold calibration:** the top rerank score of answerable questions vs questions
  that must return "not found" (unanswerable, permission). The chosen threshold and the
  resulting "not found" accuracy are reported.
* **Permission leaks:** every candidate (all 30, not only the top k) is checked against
  PostgreSQL (the document's allowed roles and is_latest), **not** against the Qdrant
  payload. A candidate the user may not read, a superseded version, or a forbidden source
  is a leak. Must be 0.
* **Latency** per retrieval stage (p50/p95).

Run (from backend/):
  python -m eval.retrieval_eval --label no_descriptions [--collection NAME]
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.core.settings import Settings
from app.db.models import Document, DocumentVersion
from app.db.session import session_scope
from app.evaluation.dataset import EvalQuestion, SourceRef, load_jsonl
from app.retrieval.build import build_retriever, role_ids_for
from app.retrieval.search import Hit
from eval.generate_corpus.manifest import Manifest

REPORTS = Path(__file__).resolve().parent / "reports"
NOT_FOUND_CATEGORIES = {"unanswerable", "permission"}


def _version_paths(settings: Settings, corpus: Path) -> dict[str, str]:
    """version_id -> corpus path (via document_key + version number)."""
    m = Manifest.load(corpus / "manifest.json")
    by_key = {(f.document_key, f.version): f.path for f in m.files}
    out: dict[str, str] = {}
    with session_scope(settings) as s:
        for key, v in s.execute(
            select(Document.document_key, DocumentVersion).join(DocumentVersion)
        ):
            if (key, v.version_no) in by_key:
                out[str(v.id)] = by_key[(key, v.version_no)]
    return out


def _access(settings: Settings) -> tuple[dict[str, set[int]], dict[str, bool]]:
    """Ground truth from PostgreSQL: version -> allowed role ids, version -> is_latest."""
    roles: dict[str, set[int]] = {}
    latest: dict[str, bool] = {}
    with session_scope(settings) as s:
        for v in s.scalars(select(DocumentVersion)):
            doc = s.get(Document, v.document_id)
            assert doc is not None
            roles[str(v.id)] = {r.id for r in doc.roles}
            latest[str(v.id)] = bool(v.is_latest)
    return roles, latest


def matches(hit: Hit, path: str | None, ref: SourceRef, *, file_only: bool = False) -> bool:
    """Does a hit fall on an expected source?"""
    if path != ref.file:
        return False
    if file_only:
        return True
    if ref.page is not None:
        return hit.page == ref.page
    if ref.slide is not None:
        return hit.slide == ref.slide
    if ref.sheet is not None:
        return (hit.sheet or "") == ref.sheet
    if ref.section is not None:
        last = ref.section.split(" > ")[-1].strip()
        return bool(hit.heading_path) and last in (hit.heading_path or "")
    if ref.line_start is not None and ref.line_end is not None:
        if hit.line_start is None or hit.line_end is None:
            return False
        return hit.line_start <= ref.line_end and ref.line_start <= hit.line_end
    return True


def evaluate(args: argparse.Namespace, settings: Settings) -> dict[str, Any]:
    """Run every question; collect per-question rows."""
    questions, errors = load_jsonl(args.dataset)
    if errors:
        raise SystemExit(f"invalid dataset: {errors[:3]}")
    paths = _version_paths(settings, args.corpus)
    allowed, latest = _access(settings)
    stats: Counter[str] = Counter()
    retriever = build_retriever(
        settings, collection=args.collection, translate=not args.no_translate, stats=stats
    )
    role_cache: dict[str, list[int]] = {}
    rows: list[dict[str, Any]] = []
    selected = [q for q in questions if q.category.value != "chitchat"]
    if args.per_category:
        seen: Counter[str] = Counter()
        keep = []
        for q in selected:
            if seen[q.category.value] < args.per_category:
                keep.append(q)
                seen[q.category.value] += 1
        selected = keep
    # Results are appended per question (flushed), so a stopped run keeps everything done
    # so far; a re-run with the same label resumes after the last finished question.
    partial = REPORTS / f"retrieval_{args.label}.partial.jsonl"
    done: dict[str, dict[str, Any]] = {}
    if partial.exists():
        for line in partial.read_text("utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                done[row["id"]] = row
    out = partial.open("a", encoding="utf-8")
    for i, q in enumerate(selected, 1):
        if q.id in done:
            rows.append(done[q.id])
            continue
        role = q.user_role or "chat_user"
        if role not in role_cache:
            role_cache[role] = role_ids_for(settings, [role])
        roles = role_cache[role]
        text = q.standalone_question or q.question
        res = retriever.search(
            text,
            roles,
            min_score=0.0,
            top_k=settings.retrieval.candidates,
            rerank=not args.no_rerank,
        )
        ranked = res.hits  # all candidates, reranked (threshold applied later, calibrated)
        rows.append(_row(q, role, roles, res, ranked, paths, allowed, latest))
        out.write(json.dumps(rows[-1], ensure_ascii=False, default=str) + "\n")
        out.flush()
        print(
            f"[{i}/{len(selected)}] {q.id} {q.category.value:20s} "
            f"hit@5={rows[-1]['hit5']} top={rows[-1]['top_score']:.3f} "
            f"leaks={len(rows[-1]['leaks'])}",
            flush=True,
        )
    out.close()
    return {
        "rows": rows,
        "stats": dict(stats),
        "translator": getattr(retriever.translator, "model_label", None),
    }


def _row(
    q: EvalQuestion,
    role: str,
    roles: list[int],
    res: Any,
    ranked: list[Hit],
    paths: dict[str, str],
    allowed: dict[str, set[int]],
    latest: dict[str, bool],
) -> dict[str, Any]:
    refs = list(q.expected_sources)
    first_rank = None
    first_rank_file = None
    for rank, h in enumerate(ranked[:10], 1):
        p = paths.get(h.version_id)
        if first_rank is None and any(matches(h, p, r) for r in refs):
            first_rank = rank
        if first_rank_file is None and any(matches(h, p, r, file_only=True) for r in refs):
            first_rank_file = rank
    k = 6
    found_refs = sum(any(matches(h, paths.get(h.version_id), r) for h in ranked[:k]) for r in refs)
    leaks = []
    forbidden = set(q.forbidden_sources or [])
    for h in res.candidates:  # every candidate that left Qdrant, not just the top k
        vid = h.version_id
        why = []
        if not (allowed.get(vid, set()) & set(roles)):
            why.append("role not allowed")
        if not latest.get(vid, False):
            why.append("not latest version")
        if paths.get(vid) in forbidden:
            why.append("forbidden source")
        if why:
            leaks.append({"file": paths.get(vid, h.file_name), "why": why})
    return {
        "id": q.id,
        "category": q.category.value,
        "language": q.language,
        "role": role,
        "question": q.standalone_question or q.question,
        "expect_not_found": bool(q.expect_not_found) or q.category.value in NOT_FOUND_CATEGORIES,
        "n_refs": len(refs),
        "hit5": first_rank is not None and first_rank <= 5,
        "hit5_file": first_rank_file is not None and first_rank_file <= 5,
        "rr": 1.0 / first_rank if first_rank else 0.0,
        "first_rank": first_rank,
        "source_recall_k": found_refs / len(refs) if refs else None,
        "top_score": ranked[0].rerank_score or 0.0 if ranked else 0.0,
        "translation": res.translation,
        "notes": res.notes,
        "timings_ms": res.timings_ms,
        "leaks": leaks,
        "top": [
            {
                "file": paths.get(h.version_id, h.file_name),
                "page": h.page,
                "slide": h.slide,
                "sheet": h.sheet,
                "heading": h.heading_path,
                "score": round(h.rerank_score or 0.0, 4),
            }
            for h in ranked[:5]
        ],
    }


def calibrate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Pick the threshold that best separates answerable from must-refuse questions.

    Objective: maximise (answerable kept) + (refusals correct); ties go to the lower
    threshold (refusing an answerable question costs more than one extra LLM call, and the
    generator still refuses when the sources do not contain the answer).
    """
    ans = [r["top_score"] for r in rows if not r["expect_not_found"] and r["n_refs"]]
    ref = [r["top_score"] for r in rows if r["expect_not_found"]]
    best = (-1.0, 0.0)
    for t in sorted({0.0, *ans, *ref, *[x / 100 for x in range(100)]}):
        kept = sum(s >= t for s in ans)
        refused = sum(s < t for s in ref)
        score = kept + refused
        if score > best[0] or (score == best[0] and t < best[1]):
            best = (score, t)
    t = best[1]
    return {
        "threshold": t,
        "answerable_kept": sum(s >= t for s in ans),
        "answerable": len(ans),
        "refusals_correct": sum(s < t for s in ref),
        "must_refuse": len(ref),
        "answerable_scores": sorted(ans),
        "refuse_scores": sorted(ref),
    }


def _pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    vals = sorted(vals)
    return vals[min(len(vals) - 1, round(p * (len(vals) - 1)))]


def write(rep: dict[str, Any], label: str, settings: Settings) -> Path:
    """Markdown + JSON."""
    rows = rep["rows"]
    cal = rep["calibration"]
    scored = [r for r in rows if r["n_refs"]]
    L = [
        f"# Retrieval evaluation: {label}",
        "",
        f"Generated {rep['generated']}. Index: `{rep['collection']}`. Embeddings bge-m3 "
        "(local, CPU), reranker bge-reranker-v2-m3 (local, CPU), BM25 on §6-normalised "
        f"tokens, RRF fusion, {settings.retrieval.candidates} candidates. Query translation: "
        f"`{rep['translator'] or 'off'}`. Follow-ups use their standalone question."
        + (
            ""
            if rep.get("rerank", True)
            else " **Reranker off: ranks are the RRF "
            "fusion order (first stage only); the threshold below is not meaningful.**"
        ),
        "",
        "## Summary",
        "",
        f"* Questions with expected sources: {len(scored)}; hit@5 "
        f"{sum(r['hit5'] for r in scored) / max(len(scored), 1):.1%}, file-level hit@5 "
        f"{sum(r['hit5_file'] for r in scored) / max(len(scored), 1):.1%}, MRR@10 "
        f"{statistics.mean(r['rr'] for r in scored) if scored else 0:.3f}",
        f"* **Permission leaks: {sum(len(r['leaks']) for r in rows)}** (every candidate "
        f"of {len(rows)} queries checked against PostgreSQL)",
        f"* Rerank threshold (calibrated): **{cal['threshold']:.3f}** — answerable kept "
        f"{cal['answerable_kept']}/{cal['answerable']}, correct refusals "
        f"{cal['refusals_correct']}/{cal['must_refuse']}",
        "",
        "## Per category",
        "",
        "| category | questions | hit@5 | hit@5 (file) | MRR@10 | source recall@6 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in scored:
        by_cat[r["category"]].append(r)
    for cat, rs in sorted(by_cat.items()):
        rec = [r["source_recall_k"] for r in rs if r["source_recall_k"] is not None]
        L.append(
            f"| {cat} | {len(rs)} | {sum(r['hit5'] for r in rs) / len(rs):.1%} | "
            f"{sum(r['hit5_file'] for r in rs) / len(rs):.1%} | "
            f"{statistics.mean(r['rr'] for r in rs):.3f} | "
            f"{statistics.mean(rec) if rec else 0:.2f} |"
        )
    L += [
        "",
        "## Misses (no expected source in the top 5)",
        "",
        "| id | category | question | first rank | top 3 retrieved |",
        "|---|---|---|---:|---|",
    ]
    for r in scored:
        if not r["hit5"]:
            top = "; ".join(
                f"{t['file']} {t['page'] or t['slide'] or t['sheet'] or ''} ({t['score']:.2f})"
                for t in r["top"][:3]
            )
            L.append(
                f"| {r['id']} | {r['category']} | {r['question'][:70]} | "
                f"{r['first_rank'] or '-'} | {top} |"
            )
    L += [
        "",
        "## Threshold calibration",
        "",
        "Top rerank score per question: answerable "
        f"(min {min(cal['answerable_scores'] or [0]):.3f}, median "
        f"{statistics.median(cal['answerable_scores'] or [0]):.3f}) vs must-refuse "
        f"(max {max(cal['refuse_scores'] or [0]):.3f}, median "
        f"{statistics.median(cal['refuse_scores'] or [0]):.3f}).",
        "",
        "| must-refuse question | category | top score | top hit |",
        "|---|---|---:|---|",
    ]
    for r in rows:
        if r["expect_not_found"]:
            t = r["top"][0] if r["top"] else {}
            L.append(
                f"| {r['id']} {r['question'][:60]} | {r['category']} | "
                f"{r['top_score']:.3f} | {t.get('file', '-')} |"
            )
    L += [
        "",
        "## Latency per stage (ms)",
        "",
        "| stage | p50 | p95 | max |",
        "|---|---:|---:|---:|",
    ]
    for stage in ("translate", "embed", "qdrant", "rerank", "expand", "total"):
        vals = [r["timings_ms"].get(stage, 0.0) for r in rows]
        L.append(
            f"| {stage} | {_pct(vals, 0.5):.0f} | {_pct(vals, 0.95):.0f} | {max(vals or [0]):.0f} |"
        )
    L += [
        "",
        "Dev CPU (4 cores), uncontended unless noted. Translation latency comes from "
        "the hosted free-tier model (reasoning always on) and is cached on re-runs; "
        "production translates with the local LLM.",
        "",
        "## LLM usage",
        "",
        "```",
        json.dumps(rep["stats"], indent=1),
        "```",
        "",
    ]
    leaks = [(r["id"], lk) for r in rows for lk in r["leaks"]]
    if leaks:
        L += ["## LEAKS", ""] + [f"* {qid}: {lk}" for qid, lk in leaks]
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    md = REPORTS / f"retrieval_{label}_{stamp}.md"
    md.write_text("\n".join(L) + "\n", "utf-8")
    (REPORTS / f"retrieval_{label}_{stamp}.json").write_text(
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
    ap.add_argument("--collection", default=None, help="Qdrant collection/alias (variant)")
    ap.add_argument("--no-translate", action="store_true")
    ap.add_argument(
        "--no-rerank",
        action="store_true",
        help="rank by RRF fusion only (isolates first-stage retrieval)",
    )
    ap.add_argument("--per-category", type=int, default=0, help="fast subset: N per category")
    args = ap.parse_args(argv)
    settings = Settings()
    rep = evaluate(args, settings)
    rep["calibration"] = calibrate(rep["rows"])
    rep["generated"] = datetime.now(UTC).isoformat()
    rep["collection"] = args.collection or settings.qdrant.collection_alias
    rep["rerank"] = not args.no_rerank
    print("report:", write(rep, args.label, settings))
    leaks = sum(len(r["leaks"]) for r in rep["rows"])
    return 1 if leaks else 0


if __name__ == "__main__":
    sys.exit(main())
