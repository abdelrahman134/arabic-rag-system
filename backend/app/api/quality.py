"""Admin: where answers go wrong, and thumbs-down answers that become verified examples."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import DB, AppSettings, CurrentUser, client_ip, require
from app.api.documents import Svc
from app.db.models import DocumentRole, DocumentVersion, Feedback, Message, Unit
from app.services.audit import audit
from app.understanding.review import FILE as VERIFIED

router = APIRouter(tags=["admin"])
Dashboard = Annotated[CurrentUser, Depends(require("view_usage_dashboard"))]
Reviewer = Annotated[CurrentUser, Depends(require("view_all_history"))]
Confirmer = Annotated[CurrentUser, Depends(require("manage_settings"))]
SEEN = Path("understanding") / "reviewed.jsonl"
LOW_QUALITY = 0.5


def _question(db: Session, m: Message) -> str:
    return (
        db.scalar(
            select(Message.content)
            .where(
                Message.conversation_id == m.conversation_id,
                Message.role == "user",
                Message.created_at <= m.created_at,
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        or ""
    )


@router.get("/admin/quality")
def quality(db: DB, cu: Dashboard, days: int = 30, limit: int = 20) -> dict[str, Any]:
    """Rates per language, failed and slow questions, scanned pages of low confidence.

    Question texts need ``view_all_history``; pages are listed only for documents the viewer
    may read.
    """
    since = datetime.now(UTC) - timedelta(days=max(1, min(days, 365)))
    limit = max(1, min(limit, 100))
    answers = db.scalars(
        select(Message)
        .where(Message.role == "assistant", Message.created_at >= since)
        .order_by(Message.created_at.desc())
    ).all()
    down = set(
        db.scalars(
            select(Feedback.message_id).where(Feedback.rating == -1, Feedback.created_at >= since)
        )
    )
    show = cu.can("view_all_history")

    def seconds(m: Message) -> float | None:
        ms = (m.timings_ms or {}).get("total")
        return round(float(ms) / 1000, 1) if ms else None

    def row(m: Message, why: str) -> dict[str, Any]:
        return {
            "message_id": m.id,
            "at": m.created_at,
            "language": m.language,
            "route": m.route,
            "seconds": seconds(m),
            "why": why,
            "question": _question(db, m) if show else None,
        }

    languages: dict[str, dict[str, Any]] = {}
    for lang in ("ar", "en"):
        mine = [m for m in answers if m.language == lang]
        times = sorted(x for m in mine if (x := seconds(m)) is not None)
        n = len(mine)
        languages[lang] = {
            "questions": n,
            "not_found": sum(m.not_found for m in mine) / n if n else None,
            "errors": sum(bool(m.error) for m in mine) / n if n else None,
            "disliked": sum(m.id in down for m in mine) / n if n else None,
            "p50_s": times[len(times) // 2] if times else None,
            "p95_s": times[min(len(times) - 1, int(0.95 * len(times)))] if times else None,
        }
    failed = [
        row(m, "error" if m.error else "disliked" if m.id in down else "not_found")
        for m in answers
        if m.error or m.not_found or m.id in down
    ][:limit]
    slow = sorted((m for m in answers if seconds(m)), key=lambda m: -(seconds(m) or 0))[:limit]
    pages = db.execute(
        select(
            Unit.page, Unit.quality_score, Unit.needs_review, Unit.quality_flags,
            DocumentVersion.file_name, DocumentVersion.document_id,
        )
        .join(DocumentVersion, DocumentVersion.id == Unit.version_id)
        .where(
            DocumentVersion.is_latest.is_(True),
            DocumentVersion.document_id.in_(
                select(DocumentRole.document_id).where(DocumentRole.role_id.in_(cu.role_ids))
            ),
            Unit.has_text_layer.is_(False),
        )
        .order_by(Unit.quality_score.asc().nulls_last())
        .limit(5000)
    ).all()  # fmt: skip
    weak = [
        {
            "file_name": name, "document_id": doc, "page": page, "score": score,
            "needs_review": review,
            "uncertain_numbers": list((flags or {}).get("uncertain_numbers") or [])[:20],
        }
        for page, score, review, flags, name, doc in pages
        if review or (score is not None and score < LOW_QUALITY)
        or (flags or {}).get("uncertain_numbers")
    ]  # fmt: skip
    return {
        "days": days,
        "languages": languages,
        "failed": failed,
        "slowest": [row(m, "slow") for m in slow],
        "scanned_pages": len(pages),
        "low_confidence_pages": weak[:limit],
        "low_confidence_total": len(weak),
    }


# --------------------------------------------------------------------------- review list
class ConfirmIn(BaseModel):
    """What the question means, as a person confirmed it; ``None``: no example from this one."""

    meaning: dict[str, Any] | None = None


def _seen(root: Path) -> dict[str, str]:
    p = root / SEEN
    if not p.exists():
        return {}
    rows = map(json.loads, p.read_text(encoding="utf-8").splitlines())
    return {r["message_id"]: r["result"] for r in rows}


def _disliked(db: Session, message_id: uuid.UUID) -> Message:
    m = db.get(Message, message_id)
    rated = db.scalar(
        select(Feedback.id).where(Feedback.message_id == message_id, Feedback.rating == -1).limit(1)
    )
    if m is None or rated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not_found")
    return m


@router.get("/admin/review")
def review_list(
    db: DB, _: Reviewer, settings: AppSettings, limit: int = 50
) -> list[dict[str, Any]]:
    """Answers rated down that nobody has looked at yet, newest first."""
    seen, had = _seen(settings.storage_root), set()
    out: list[dict[str, Any]] = []
    for f, m in db.execute(
        select(Feedback, Message)
        .join(Message, Message.id == Feedback.message_id)
        .where(Feedback.rating == -1)
        .order_by(Feedback.created_at.desc())
        .limit(500)
    ).all():
        if str(m.id) in seen or m.id in had or len(out) >= min(limit, 200):
            continue
        had.add(m.id)
        out.append(
            {"message_id": m.id, "at": f.created_at, "question": _question(db, m),
             "answer": m.content, "comment": f.comment, "language": m.language}
        )  # fmt: skip
    return out


@router.post("/admin/review/{message_id}/understand")
async def understand(message_id: uuid.UUID, db: DB, cu: Reviewer, svc: Svc) -> dict[str, Any]:
    """How the system understands the question now: the starting point for the correction."""
    q = _question(db, _disliked(db, message_id))
    service = (await anyio.to_thread.run_sync(svc.pipeline)).understanding()  # type: ignore[attr-defined]
    async with svc.limiter.slot():
        u = await anyio.to_thread.run_sync(
            lambda: service.ask(q, "ar" if any("\u0600" <= c <= "\u06ff" for c in q) else "en",
                                cu.role_ids, [])
        )  # fmt: skip
    return {
        "question": q,
        "meaning": u.meaning.model_dump(exclude_defaults=True, exclude_none=True)
        if u.meaning
        else {"domain": "documents"},
        "understood": (u.public or {}).get("understood"),
    }


@router.post("/admin/review/{message_id}/confirm")
def confirm(
    message_id: uuid.UUID, body: ConfirmIn, request: Request, db: DB, cu: Confirmer, svc: Svc,
    settings: AppSettings,
) -> dict[str, Any]:  # fmt: skip
    """Store the confirmed meaning as a verified example (real vessel names are replaced)."""
    from app.services.rbac import ssb_role_ids
    from app.understanding.review import import_rows
    from app.understanding.store import open_store

    q = _question(db, _disliked(db, message_id))
    result = "skipped"
    if body.meaning is not None:
        with open_store(db, ssb_role_ids(db, cu.role_ids), svc.storage) as store:  # type: ignore[arg-type]
            row = {"verified": True, "question": q, "meaning": body.meaning}
            added, problems = import_rows([row], store.index, settings.storage_root / VERIFIED)
        if problems:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=problems[0][:300])
        result = "added" if added else "known"
        pipeline = svc.pipeline()
        if added and hasattr(pipeline, "understanding"):
            pipeline.understanding().reload_examples()
    p = settings.storage_root / SEEN
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"message_id": str(message_id), "result": result}) + "\n")
    audit(db, "feedback_reviewed", user=cu.user, target_type="message", target_id=message_id,
          details={"result": result}, ip=client_ip(request))  # fmt: skip
    db.commit()
    return {"result": result}


__all__ = ["router"]
