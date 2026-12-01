"""Request dependencies: settings, DB session, current user and permission checks."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import decode_token
from app.core.settings import Settings
from app.db.models import User
from app.db.session import get_engine
from app.services.rbac import user_permissions, user_role_ids
from app.services.sessions import SessionInvalid, check_session

_bearer = HTTPBearer(auto_error=False)


def get_app_settings(request: Request) -> Settings:
    """Settings the app was created with."""
    settings: Settings = request.app.state.settings
    return settings


def get_db(settings: Annotated[Settings, Depends(get_app_settings)]) -> Iterator[Session]:
    """One transactional session per request: commit on success, roll back on error."""
    session = sessionmaker(bind=get_engine(settings), expire_on_commit=False)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@dataclass
class CurrentUser:
    """The authenticated user with resolved permissions and visibility roles."""

    user: User
    permissions: set[str]
    role_ids: list[int]
    session_id: uuid.UUID | None = None

    @property
    def id(self) -> uuid.UUID:
        """User id."""
        return self.user.id

    def can(self, permission: str) -> bool:
        """Whether the user holds ``permission``."""
        return permission in self.permissions


def client_ip(request: Request) -> str | None:
    """Peer address (the reverse proxy is trusted to set X-Forwarded-For)."""
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else None


def _unauthorized(detail: str = "not_authenticated") -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": "Bearer"}
    )


def current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> CurrentUser:
    """Resolve the bearer access token to an active, unlocked user."""
    if creds is None:
        raise _unauthorized()
    try:
        claims = decode_token(settings, creds.credentials, "access")
        user_id = uuid.UUID(str(claims["sub"]))
    except (jwt.InvalidTokenError, ValueError, KeyError) as exc:
        raise _unauthorized("invalid_token") from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise _unauthorized("inactive_user")
    try:
        session = check_session(db, settings, claims.get("sid"), user.id)
    except SessionInvalid as exc:
        raise _unauthorized(exc.reason) from exc
    if user.locked_until and user.locked_until > datetime.now(UTC):
        raise _unauthorized("account_locked")
    return CurrentUser(user, user_permissions(db, user.id), user_role_ids(user), session.id)


def require(*permissions: str, any_of: bool = False) -> Callable[..., CurrentUser]:
    """Dependency: the current user must hold all (or, with ``any_of``, one) of
    ``permissions``; otherwise 403."""

    def check(cu: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
        held = [p in cu.permissions for p in permissions]
        if not (any(held) if any_of else all(held)):
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="permission_denied")
        return cu

    return check


DB = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]
User_ = Annotated[CurrentUser, Depends(current_user)]
