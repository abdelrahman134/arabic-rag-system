"""Passwords (argon2id), password policy and JWT access/refresh tokens (CLAUDE.md §9)."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.core.settings import Settings

_hasher = PasswordHasher()  # argon2id with the library's recommended parameters
ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    """argon2id hash."""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Constant-time verification; False on any mismatch or malformed hash."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """True when the hash uses outdated parameters."""
    return _hasher.check_needs_rehash(password_hash)


def password_problems(password: str, settings: Settings, username: str = "") -> list[str]:
    """Policy violations as stable codes (translated by the UI)."""
    cfg = settings.auth
    problems = []
    if len(password) < cfg.password_min_length:
        problems.append(f"min_length:{cfg.password_min_length}")
    classes = sum(
        [
            any(c.islower() for c in password),
            any(c.isupper() for c in password),
            any(c.isdigit() for c in password),
            any(not c.isalnum() for c in password),
        ]
    )
    if classes < cfg.password_require_classes:
        problems.append(f"char_classes:{cfg.password_require_classes}")
    if username and username.lower() in password.lower():
        problems.append("contains_username")
    return problems


def _secret(settings: Settings) -> str:
    secret = settings.auth.jwt_secret.get_secret_value()
    if not secret:
        raise RuntimeError("AUTH_JWT_SECRET is not set")
    return secret


@dataclass(frozen=True)
class TokenPair:
    """Issued tokens; the refresh jti is stored server-side so it can be revoked."""

    access: str
    refresh: str
    refresh_jti: str
    refresh_expires: datetime
    access_expires_in: int
    csrf: str


def issue_tokens(
    settings: Settings, user_id: uuid.UUID, session_id: uuid.UUID, csrf: str | None = None
) -> TokenPair:
    """A short-lived access token and a revocable refresh token, both bound to a session.

    The refresh token also carries the CSRF token; refresh/logout must present the same
    value in a header (it is readable only by our own pages, from a SameSite cookie).
    """
    now = datetime.now(UTC)
    access_ttl = timedelta(minutes=settings.auth.access_token_minutes)
    refresh_exp = now + timedelta(days=settings.auth.refresh_token_days)
    jti = secrets.token_hex(16)
    csrf = csrf or secrets.token_urlsafe(24)
    sid = str(session_id)
    access = jwt.encode(
        {"sub": str(user_id), "sid": sid, "typ": "access", "iat": now, "exp": now + access_ttl},
        _secret(settings),
        algorithm=ALGORITHM,
    )
    refresh = jwt.encode(
        {
            "sub": str(user_id),
            "sid": sid,
            "typ": "refresh",
            "jti": jti,
            "csrf": csrf,
            "iat": now,
            "exp": refresh_exp,
        },
        _secret(settings),
        algorithm=ALGORITHM,
    )
    return TokenPair(access, refresh, jti, refresh_exp, int(access_ttl.total_seconds()), csrf)


def decode_token(settings: Settings, token: str, typ: str) -> dict[str, Any]:
    """Validated claims; raises ``jwt.InvalidTokenError`` on any problem."""
    claims: dict[str, Any] = jwt.decode(
        token, _secret(settings), algorithms=[ALGORITHM], options={"require": ["exp", "sub"]}
    )
    if claims.get("typ") != typ:
        raise jwt.InvalidTokenError("wrong token type")
    return claims
