"""Authentication: login (with lockout), refresh-token rotation, logout, profile, password."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select, update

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
from app.db.models import RefreshToken, User
from app.services.audit import audit

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    """Credentials."""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class TokenOut(BaseModel):
    """Issued tokens."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class RefreshIn(BaseModel):
    """A refresh token."""

    refresh_token: str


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


def _issue(db: DB, settings: Settings, user: User) -> TokenOut:
    pair = issue_tokens(settings, user.id)
    db.add(RefreshToken(jti=pair.refresh_jti, user_id=user.id, expires_at=pair.refresh_expires))
    return TokenOut(
        access_token=pair.access, refresh_token=pair.refresh, expires_in=pair.access_expires_in
    )


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: DB, settings: AppSettings) -> TokenOut:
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
    audit(db, "login", user=user, ip=ip)
    return _issue(db, settings, user)


@router.post("/refresh", response_model=TokenOut)
def refresh(body: RefreshIn, db: DB, settings: AppSettings) -> TokenOut:
    """Rotate: the presented refresh token is revoked and a new pair issued."""
    try:
        claims = decode_token(settings, body.refresh_token, "refresh")
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid_token") from exc
    row = db.get(RefreshToken, str(claims.get("jti", "")))
    if row is None or row.revoked_at is not None:
        if row is not None:  # reuse of a rotated token: revoke the whole family
            db.execute(
                update(RefreshToken)
                .where(RefreshToken.user_id == row.user_id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=datetime.now(UTC))
            )
            db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid_token")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="inactive_user")
    if user.locked_until and user.locked_until > datetime.now(UTC):
        raise HTTPException(status.HTTP_423_LOCKED, detail="account_locked")
    row.revoked_at = datetime.now(UTC)
    return _issue(db, settings, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: RefreshIn, db: DB, settings: AppSettings, cu: User_) -> None:
    """Revoke the given refresh token (the access token expires on its own)."""
    try:
        claims = decode_token(settings, body.refresh_token, "refresh")
    except jwt.InvalidTokenError:
        return
    row = db.get(RefreshToken, str(claims.get("jti", "")))
    if row is not None and row.user_id == cu.id and row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
    audit(db, "logout", user=cu.user)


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
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == u.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    audit(db, "password_changed", user=u)
