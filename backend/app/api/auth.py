"""Authentication: login (with lockout), refresh-token rotation, logout, profile, password."""

from __future__ import annotations

import contextlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, AppSettings, User_, client_ip
from app.core.security import (
    decode_token,
    hash_password,
    issue_tokens,
    needs_rehash,
    password_problems,
    verify_password,
)
from app.core.settings import Settings
from app.db.models import AuthSession, RefreshToken, User
from app.services.audit import audit
from app.services.sessions import SessionInvalid, check_session, revoke

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    """Credentials."""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class TokenOut(BaseModel):
    """The access token (kept in memory by the UI). The refresh token is only ever sent
    as an httpOnly cookie; ``csrf_token`` must accompany refresh and logout."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    csrf_token: str


class MeOut(BaseModel):
    """The current user's profile and effective permissions."""

    id: uuid.UUID
    username: str
    display_name: str
    roles: list[str]
    permissions: list[str]
    ui_language: str | None
    must_change_password: bool


class PasswordIn(BaseModel):
    """Password change."""

    current_password: str
    new_password: str = Field(min_length=1, max_length=256)


class ProfileIn(BaseModel):
    """Editable profile fields."""

    ui_language: str | None = Field(default=None, pattern="^(ar|en)$")
    display_name: str | None = Field(default=None, max_length=200)


REFRESH_COOKIE = "rag_refresh"
CSRF_COOKIE = "rag_csrf"
CSRF_HEADER = "X-CSRF-Token"
REFRESH_PATH = "/api/auth"


def _set_cookies(response: Response, settings: Settings, refresh: str, csrf: str) -> None:
    """Session cookies (no Max-Age/Expires): the browser drops them when it closes."""
    secure = settings.auth.cookie_secure
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        httponly=True,
        secure=secure,
        samesite="strict",
        path=REFRESH_PATH,
    )
    # readable by our pages (double-submit); useless to another site (SameSite=Strict)
    response.set_cookie(
        CSRF_COOKIE, csrf, httponly=False, secure=secure, samesite="strict", path="/"
    )


def _clear_cookies(response: Response, settings: Settings) -> None:
    secure = settings.auth.cookie_secure
    response.delete_cookie(
        REFRESH_COOKIE, path=REFRESH_PATH, secure=secure, httponly=True, samesite="strict"
    )
    response.delete_cookie(CSRF_COOKIE, path="/", secure=secure, samesite="strict")


def _issue(
    db: DB, settings: Settings, user: User, session_id: uuid.UUID, response: Response
) -> TokenOut:
    pair = issue_tokens(settings, user.id, session_id)
    db.add(
        RefreshToken(
            jti=pair.refresh_jti,
            user_id=user.id,
            session_id=session_id,
            expires_at=pair.refresh_expires,
        )
    )
    _set_cookies(response, settings, pair.refresh, pair.csrf)
    return TokenOut(
        access_token=pair.access, expires_in=pair.access_expires_in, csrf_token=pair.csrf
    )


def _refresh_claims(request: Request, settings: Settings) -> dict[str, Any]:
    """Validated refresh claims from the cookie, with the CSRF header checked."""
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="not_authenticated")
    try:
        claims = decode_token(settings, token, "refresh")
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid_token") from exc
    header = request.headers.get(CSRF_HEADER, "")
    expected = str(claims.get("csrf", ""))
    if not expected or not secrets.compare_digest(header, expected):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="csrf_failed")
    return claims


@router.post("/login", response_model=TokenOut)
def login(
    body: LoginIn, request: Request, response: Response, db: DB, settings: AppSettings
) -> TokenOut:
    """Username/password login. Repeated failures lock the account for a while."""
    now = datetime.now(UTC)
    ip = client_ip(request)
    user = db.scalar(select(User).where(User.username == body.username))
    if user is None or not user.is_active:
        audit(db, "login_failed", username=body.username, details={"reason": "unknown"}, ip=ip)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid_credentials")
    if user.locked_until and user.locked_until > now:
        audit(db, "login_failed", user=user, details={"reason": "locked"}, ip=ip)
        db.commit()
        raise HTTPException(status.HTTP_423_LOCKED, detail="account_locked")
    if not verify_password(user.password_hash, body.password):
        user.failed_logins += 1
        details: dict[str, object] = {"reason": "password", "failures": user.failed_logins}
        if user.failed_logins >= settings.auth.lockout_threshold:
            user.locked_until = now + timedelta(minutes=settings.auth.lockout_minutes)
            user.failed_logins = 0
            details["locked_until"] = user.locked_until.isoformat()
            audit(db, "account_locked", user=user, ip=ip)
        audit(db, "login_failed", user=user, details=details, ip=ip)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid_credentials")
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    session = AuthSession(user_id=user.id, ip=ip)
    db.add(session)
    db.flush()
    audit(db, "login", user=user, ip=ip)
    return _issue(db, settings, user, session.id, response)


@router.post("/refresh", response_model=TokenOut)
def refresh(request: Request, response: Response, db: DB, settings: AppSettings) -> TokenOut:
    """New access token from the refresh cookie (rotated). Needs the CSRF header.

    Presenting an already-rotated refresh token (theft or replay) ends the session.
    """
    claims = _refresh_claims(request, settings)
    row = db.get(RefreshToken, str(claims.get("jti", "")))
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid_token")
    if row.revoked_at is not None:
        session = db.get(AuthSession, row.session_id) if row.session_id else None
        if session is None or session.revoked_at is not None:
            # the session already ended (idle, logout, password change)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="session_expired")
        revoke(db, session.id, "token_reuse")  # a rotated token replayed: end the session
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid_token")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="inactive_user")
    if user.locked_until and user.locked_until > datetime.now(UTC):
        raise HTTPException(status.HTTP_423_LOCKED, detail="account_locked")
    try:
        session = check_session(db, settings, claims.get("sid"), user.id)
    except SessionInvalid as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=exc.reason) from exc
    row.revoked_at = datetime.now(UTC)
    return _issue(db, settings, user, session.id, response)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, db: DB, settings: AppSettings) -> Response:
    """End the session (refresh cookie + CSRF header) and clear the cookies."""
    out = Response(status_code=status.HTTP_204_NO_CONTENT)
    try:
        claims = _refresh_claims(request, settings)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_403_FORBIDDEN:
            raise
        _clear_cookies(out, settings)  # no valid session: just clear what the browser has
        return out
    with contextlib.suppress(ValueError):
        revoke(db, uuid.UUID(str(claims.get("sid"))), "logout")
    user = db.get(User, uuid.UUID(str(claims["sub"])))
    if user is not None:
        audit(db, "logout", user=user, ip=client_ip(request))
    _clear_cookies(out, settings)
    return out


@router.get("/me", response_model=MeOut)
def me(cu: User_) -> MeOut:
    """Profile and effective permissions (the UI hides actions the user can't take)."""
    u = cu.user
    return MeOut(
        id=u.id,
        username=u.username,
        display_name=u.display_name,
        roles=sorted(r.name for r in u.roles),
        permissions=sorted(cu.permissions),
        ui_language=u.ui_language,
        must_change_password=u.must_change_password,
    )


@router.patch("/me", response_model=MeOut)
def update_me(body: ProfileIn, db: DB, cu: User_) -> MeOut:
    """Update own language preference / display name."""
    u = db.merge(cu.user)
    if body.ui_language is not None:
        u.ui_language = body.ui_language
    if body.display_name is not None:
        u.display_name = body.display_name
    db.flush()
    cu.user = u
    return me(cu)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: PasswordIn, db: DB, settings: AppSettings, cu: User_) -> None:
    """Change own password (policy enforced); other sessions' refresh tokens are revoked."""
    u = db.merge(cu.user)
    if not verify_password(u.password_hash, body.current_password):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="wrong_password")
    problems = password_problems(body.new_password, settings, u.username)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=problems)
    u.password_hash = hash_password(body.new_password)
    u.must_change_password = False
    # other browsers are signed out; this one keeps its session
    for sid in db.scalars(
        select(AuthSession.id).where(
            AuthSession.user_id == u.id,
            AuthSession.revoked_at.is_(None),
            AuthSession.id != cu.session_id,
        )
    ):
        revoke(db, sid, "password_changed")
    audit(db, "password_changed", user=u)
