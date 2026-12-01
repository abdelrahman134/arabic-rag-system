"""Browser sessions: idle timeout, revocation (logout, password change, token reuse)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.db.models import AuthSession, RefreshToken

TOUCH_EVERY = timedelta(seconds=60)  # write last_seen at most once a minute per session


class SessionInvalid(Exception):
    """The session is unknown, revoked or idle for too long (``reason`` says which)."""

    def __init__(self, reason: str) -> None:
        """Keep the reason code (sent to the client as the error detail)."""
        super().__init__(reason)
        self.reason = reason


def check_session(db: Session, settings: Settings, sid: object, user_id: uuid.UUID) -> AuthSession:
    """Validate and touch a session; revoke it when the idle timeout has passed."""
    try:
        session_id = uuid.UUID(str(sid))
    except ValueError as exc:
        raise SessionInvalid("invalid_token") from exc
    s = db.get(AuthSession, session_id)
    if s is None or s.user_id != user_id or s.revoked_at is not None:
        raise SessionInvalid("session_expired")
    now = datetime.now(UTC)
    idle = settings.auth.idle_timeout_minutes
    if idle and now - s.last_seen_at > timedelta(minutes=idle):
        revoke(db, s.id, "idle")
        db.commit()
        raise SessionInvalid("session_expired")
    if now - s.last_seen_at > TOUCH_EVERY:
        s.last_seen_at = now
    return s


def revoke(db: Session, session_id: uuid.UUID, reason: str) -> None:
    """End one session and its refresh tokens."""
    now = datetime.now(UTC)
    db.execute(
        update(AuthSession)
        .where(AuthSession.id == session_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now, revoked_reason=reason)
    )
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.session_id == session_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


def revoke_all(db: Session, user_id: uuid.UUID, reason: str) -> None:
    """End every session of a user (password change, deactivation)."""
    now = datetime.now(UTC)
    db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now, revoked_reason=reason)
    )
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
