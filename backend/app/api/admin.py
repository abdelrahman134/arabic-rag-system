"""Admin: audit log, usage dashboard, feedback, runtime settings; public UI config."""

from __future__ import annotations

import statistics
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import DB, AppSettings, CurrentUser, require
from app.core.settings import Settings
from app.db.models import (
    AppSetting,
    AuditLog,
    Conversation,
    Document,
    DocumentVersion,
    Feedback,
    Message,
    Role,
    User,
)
from app.services.audit import audit

router = APIRouter(tags=["admin"])
Auditors = Annotated[CurrentUser, Depends(require("view_audit_log"))]
Dashboard = Annotated[CurrentUser, Depends(require("view_usage_dashboard"))]
SettingsAdmin = Annotated[CurrentUser, Depends(require("manage_settings"))]


class AuditOut(BaseModel):
    """An audit entry."""

    id: int
    at: datetime
    username: str
    action: str
    target_type: str | None
    target_id: str | None
    details: dict[str, Any]
    ip: str | None


class AuditPage(BaseModel):
    """A page of audit entries."""

    items: list[AuditOut]
    total: int


class FeedbackRow(BaseModel):
    """Feedback with the question and answer it rates."""

    id: int
    at: datetime
    username: str
    rating: int
    comment: str
    question: str
    answer: str
    conversation_id: uuid.UUID
    message_id: uuid.UUID


# --------------------------------------------------------------------------- audit
@router.get("/admin/audit", response_model=AuditPage)
def audit_log(
    db: DB,
    _: Auditors,
    action: str | None = None,
    username: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 100,
    offset: int = 0,
) -> AuditPage:
    """Filterable audit log (newest first)."""
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if username:
        stmt = stmt.where(AuditLog.username.ilike(f"%{username}%"))
    if since:
        stmt = stmt.where(AuditLog.at >= since)
    if until:
        stmt = stmt.where(AuditLog.at < until)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(AuditLog.id.desc()).limit(min(limit, 500)).offset(offset))
    return AuditPage(
        items=[
            AuditOut(
                id=a.id,
                at=a.at,
                username=a.username,
                action=a.action,
                target_type=a.target_type,
                target_id=a.target_id,
                details=dict(a.details or {}),
                ip=a.ip,
            )
            for a in rows
        ],
        total=total,
    )


@router.get("/admin/audit/actions", response_model=list[str])
def audit_actions(db: DB, _: Auditors) -> list[str]:
    """Distinct actions (for the filter menu)."""
    return sorted(db.scalars(select(AuditLog.action).distinct()))


# --------------------------------------------------------------------------- usage
def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, max(0, round(q * (len(s) - 1))))]


@router.get("/admin/usage")
def usage(db: DB, _: Dashboard, days: int = 30) -> dict[str, Any]:
    """Questions, users, latency, not-found rate, feedback and documents."""
    days = max(1, min(days, 365))
    since = datetime.now(UTC) - timedelta(days=days)
    answers = db.execute(
        select(
            Message.created_at,
            Message.not_found,
            Message.error,
            Message.timings_ms,
            Message.language,
            Conversation.user_id,
        )
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Message.role == "assistant", Message.created_at >= since)
    ).all()
    per_day: dict[str, dict[str, Any]] = {}
    latencies: list[float] = []
    users: set[uuid.UUID] = set()
    langs: dict[str, int] = {}
    for at, nf, err, timings, lang, uid in answers:
        d = per_day.setdefault(
            at.date().isoformat(), {"questions": 0, "not_found": 0, "errors": 0, "users": set()}
        )
        d["questions"] += 1
        d["not_found"] += int(bool(nf))
        d["errors"] += int(bool(err))
        d["users"].add(uid)
        users.add(uid)
        if lang:
            langs[lang] = langs.get(lang, 0) + 1
        total = (timings or {}).get("total")
        if total:
            latencies.append(float(total) / 1000)
    fb = db.execute(
        select(Feedback.rating, func.count())
        .where(Feedback.created_at >= since)
        .group_by(Feedback.rating)
    ).all()
    statuses = db.execute(
        select(DocumentVersion.status, func.count())
        .where(DocumentVersion.is_latest.is_(True) | (DocumentVersion.version_no == 1))
        .group_by(DocumentVersion.status)
    ).all()
    n = len(answers)
    return {
        "days": days,
        "questions": n,
        "active_users": len(users),
        "not_found_rate": sum(a[1] for a in answers) / n if n else None,
        "error_rate": sum(bool(a[2]) for a in answers) / n if n else None,
        "latency_s": {
            "p50": statistics.median(latencies) if latencies else None,
            "p95": _pct(latencies, 0.95),
        },
        "languages": langs,
        "feedback": {"up": dict(fb).get(1, 0), "down": dict(fb).get(-1, 0)},
        "per_day": [
            {
                "date": k,
                "questions": v["questions"],
                "not_found": v["not_found"],
                "errors": v["errors"],
                "users": len(v["users"]),
            }
            for k, v in sorted(per_day.items())
        ],
        "documents": {
            "total": db.scalar(select(func.count()).select_from(Document)) or 0,
            "versions_by_status": {s.value: c for s, c in statuses},
        },
        "users": {
            "total": db.scalar(select(func.count()).select_from(User)) or 0,
            "active": db.scalar(select(func.count()).where(User.is_active.is_(True))) or 0,
        },
    }


@router.get("/admin/feedback", response_model=list[FeedbackRow])
def feedback(
    db: DB, _: Dashboard, rating: int | None = None, limit: int = 100, offset: int = 0
) -> list[FeedbackRow]:
    """Feedback with the rated answer and the question before it."""
    stmt = (
        select(Feedback, Message, User)
        .join(Message, Message.id == Feedback.message_id)
        .join(User, User.id == Feedback.user_id)
    )
    if rating in (1, -1):
        stmt = stmt.where(Feedback.rating == rating)
    out = []
    for f, m, u in db.execute(
        stmt.order_by(Feedback.created_at.desc()).limit(min(limit, 500)).offset(offset)
    ).all():
        q = db.scalar(
            select(Message.content)
            .where(
                Message.conversation_id == m.conversation_id,
                Message.role == "user",
                Message.created_at <= m.created_at,
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        out.append(
            FeedbackRow(
                id=f.id,
                at=f.created_at,
                username=u.username,
                rating=f.rating,
                comment=f.comment,
                question=q or "",
                answer=m.content,
                conversation_id=m.conversation_id,
                message_id=m.id,
            )
        )
    return out


# --------------------------------------------------------------------------- settings
EDITABLE: dict[str, type] = {
    "default_document_roles": list,
    "ui_default_language": str,
    "digit_style": str,
    "history_turns": int,
    "admin_can_view_deleted_history": bool,
}
_CHOICES = {"ui_default_language": {"ar", "en"}, "digit_style": {"western", "arabic_indic"}}


def _validate(db: Session, key: str, raw: Any) -> Any:
    kind = EDITABLE[key]
    value: Any = raw
    if (kind is int and isinstance(raw, bool)) or not isinstance(raw, kind):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"invalid_setting:{key}")
    if key in _CHOICES and value not in _CHOICES[key]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"invalid_setting:{key}")
    if key == "history_turns" and not 0 <= value <= 50:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid_setting:history_turns"
        )
    if key == "default_document_roles":
        if not value or not all(isinstance(v, str) for v in value):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="invalid_setting:default_document_roles",
            )
        known = set(db.scalars(select(Role.name).where(Role.name.in_(value))))
        if known != set(value):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"unknown_roles:{sorted(set(value) - known)}",
            )
    return value


def apply_stored_settings(db: Session, settings: Settings) -> None:
    """Overlay values saved on the Settings page on the env defaults (at startup)."""
    for row in db.scalars(select(AppSetting)):
        if row.key in EDITABLE:
            setattr(settings, row.key, row.value)


def _effective(settings: Settings) -> dict[str, Any]:
    """Read-only view of the main configuration (no secrets)."""
    return {
        "llm": {
            "provider": settings.llm.provider,
            "model": settings.llm.model,
            "max_context_tokens": settings.llm.max_context_tokens,
        },
        "embedding": {"model": settings.embedding.model, "device": settings.embedding.device.value},
        "reranker": {
            "model": settings.reranker.model,
            "device": settings.reranker.device.value,
            "fp16": settings.reranker.fp16,
        },
        "retrieval": {
            "candidates": settings.retrieval.candidates,
            "rerank_top_k": settings.retrieval.rerank_top_k,
            "rerank_min_score": settings.retrieval.rerank_min_score,
            "cross_lingual_expansion": settings.retrieval.cross_lingual_expansion,
        },
        "concurrency": {
            "chat_max_inflight": settings.concurrency.chat_max_inflight,
            "chat_queue_max": settings.concurrency.chat_queue_max,
        },
        "ocr": {"backend": settings.ocr.backend, "device": settings.ocr.device.value},
        "allow_remote_models": settings.allow_remote_models,
        "upload_max_mb": settings.upload_max_mb,
    }


@router.get("/admin/settings")
def get_settings_page(settings: AppSettings, _: SettingsAdmin) -> dict[str, Any]:
    """Editable values (current) and the read-only effective configuration."""
    return {
        "editable": {k: getattr(settings, k) for k in EDITABLE},
        "effective": _effective(settings),
    }


@router.put("/admin/settings")
def put_settings(
    body: dict[str, Any], db: DB, settings: AppSettings, cu: SettingsAdmin
) -> dict[str, Any]:
    """Change editable values (validated, stored, applied immediately, audited)."""
    unknown = sorted(set(body) - set(EDITABLE))
    if unknown:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"not_editable:{unknown}")
    changes = {}
    for key, value in body.items():
        value = _validate(db, key, value)
        before = getattr(settings, key)
        row = db.get(AppSetting, key)
        if row is None:
            db.add(AppSetting(key=key, value=value, updated_by=cu.id))
        else:
            row.value, row.updated_by, row.updated_at = value, cu.id, datetime.now(UTC)
        setattr(settings, key, value)
        changes[key] = {"before": before, "after": value}
    audit(db, "settings_changed", user=cu.user, details=changes)
    return get_settings_page(settings, cu)


@router.get("/config")
def public_config(request: Request) -> dict[str, Any]:
    """Unauthenticated UI bootstrap values."""
    s: Settings = request.app.state.settings
    return {
        "ui_default_language": s.ui_default_language,
        "digit_style": s.digit_style,
        "document_delete_mode": s.document_delete_mode,
        "trash_retention_days": s.trash_retention_days,
    }
