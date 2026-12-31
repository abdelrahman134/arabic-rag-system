"""Evaluation runs from the admin Evaluation page (CLAUDE.md §3.8, §13).

The client's own test questions run through the same answer pipeline as chat, as a user
holding the item's roles (or the runner's), and are graded with the same rules as the
offline evaluation (:mod:`app.evaluation.grading`). Rows are saved after every question,
so a run that stops keeps its results.
"""

from __future__ import annotations

import logging
import statistics
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.language import detect_language, question_language
from app.db.models import EvalItem, EvalRun, EvalSet, Role
from app.evaluation.grading import CITE, contains, numbers_supported

logger = logging.getLogger(__name__)


def grade(item: EvalItem, answer: Any) -> dict[str, Any]:
    """One graded row."""
    cited_files = sorted({s.file_name for s in answer.sources if s.n in set(answer.cited)})
    expected = set(item.expected_files or [])
    if item.expect_not_found:
        correct = bool(answer.not_found)
    else:
        correct = (
            not answer.not_found
            and bool(answer.text)
            and all(contains(answer.text, m, item.expected_answer) for m in item.must_contain)
        )
    q_lang = question_language(item.question)
    a_lang = detect_language(CITE.sub(" ", answer.text)) if answer.text else None
    src = "\n".join(s.text for s in answer.sources)
    num_ok, num_total = (0, 0) if answer.not_found else numbers_supported(answer.text, src)
    return {
        "item_id": item.id,
        "question": item.question,
        "expected_answer": item.expected_answer,
        "answer": answer.text,
        "not_found": bool(answer.not_found),
        "expect_not_found": item.expect_not_found,
        "correct": correct,
        "false_refusal": (not item.expect_not_found) and bool(answer.not_found),
        "language_match": a_lang is None or q_lang is None or a_lang == q_lang,
        "cited_files": cited_files,
        "citation_ok": bool(set(cited_files) & expected)
        if expected and not answer.not_found
        else None,
        "numbers_supported": num_ok,
        "numbers_total": num_total,
        "route": answer.route,
        "error": answer.llm_error,
        "latency_ms": round((answer.timings_ms or {}).get("total", 0.0)),
    }


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Headline metrics of a run."""
    if not rows:
        return {"questions": 0}
    answerable = [r for r in rows if not r["expect_not_found"]]
    refuse = [r for r in rows if r["expect_not_found"]]
    cites = [r["citation_ok"] for r in rows if r["citation_ok"] is not None]
    nums = sum(r["numbers_total"] for r in rows)
    lat = [r["latency_ms"] for r in rows if r["latency_ms"]]
    return {
        "questions": len(rows),
        "accuracy": sum(r["correct"] for r in rows) / len(rows),
        "accuracy_answerable": (
            sum(r["correct"] for r in answerable) / len(answerable) if answerable else None
        ),
        "not_found_correct": sum(r["correct"] for r in refuse) / len(refuse) if refuse else None,
        "false_refusals": sum(r["false_refusal"] for r in rows),
        "language_match": sum(r["language_match"] for r in rows) / len(rows),
        "citation_correct": sum(cites) / len(cites) if cites else None,
        "numbers_supported": sum(r["numbers_supported"] for r in rows) / nums if nums else None,
        "errors": sum(bool(r["error"]) for r in rows),
        "latency_p50_ms": statistics.median(lat) if lat else None,
        "latency_p95_ms": sorted(lat)[max(0, int(len(lat) * 0.95) - 1)] if lat else None,
    }


def run_evaluation(
    session_factory: Callable[[], Session],
    pipeline: Any,
    run_id: uuid.UUID,
    default_role_ids: list[int],
) -> None:
    """Execute a queued run (resumes: items already in ``rows`` are skipped)."""
    with session_factory() as s:
        run = s.get(EvalRun, run_id)
        if run is None:
            return
        eval_set = s.get(EvalSet, run.set_id)
        items = list(eval_set.items) if eval_set else []
        roles = {r.name: r.id for r in s.scalars(select(Role))}
        run.status, run.model = "running", pipeline.model_label
        s.commit()
        done = {r["item_id"] for r in run.rows or []}
        try:
            for item in items:
                if item.id in done:
                    continue
                role_ids = (
                    sorted(roles[n] for n in item.role_names if n in roles)
                    if item.role_names
                    else default_role_ids
                )
                answer = pipeline.answer(item.question, role_ids)
                run.rows = [*(run.rows or []), grade(item, answer)]
                run.summary = summarise(run.rows)
                s.commit()
            run.status = "finished"
        except Exception as exc:
            logger.exception("evaluation run failed", extra={"run_id": str(run_id)})
            s.rollback()
            run = s.get(EvalRun, run_id)
            if run is None:
                return
            run.status, run.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
        run.finished_at = datetime.now(UTC)
        run.summary = summarise(run.rows or [])
        s.commit()
