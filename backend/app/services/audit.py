"""Audit log writer (CLAUDE.md §9): logins, uploads, deletions, visibility and role changes,
questions asked (metadata only), evaluation runs."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AuditLog, User


def audit(
    session: Session,
    action: str,
    *,
    user: User | None = None,
    username: str = "",
    target_type: str | None = None,
    target_id: object | None = None,
    details: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    """Add one audit row to the session (committed with the caller's transaction)."""
    session.add(
        AuditLog(
            user_id=user.id if user else None,
            username=user.username if user else username,
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            details=details or {},
            ip=ip,
        )
    )
