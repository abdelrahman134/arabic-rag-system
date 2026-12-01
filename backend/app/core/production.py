"""Production safety checks (``APP_ENV=production``): refuse to start on unsafe settings.

Also used by ``python -m app.cli doctor``. Each problem is (level, code, message); level
"error" stops the API/worker in production, "warn" is reported only.
"""

from __future__ import annotations

from app.core.settings import Settings

PLACEHOLDERS = ("change-me", "changeme", "example", "secret", "password")


def production_problems(settings: Settings) -> list[tuple[str, str, str]]:
    """Unsafe or suspicious settings for a production server."""
    out: list[tuple[str, str, str]] = []
    if settings.allow_remote_models:
        out.append(("error", "remote_models", "ALLOW_REMOTE_MODELS must be false in production"))
    jwt = settings.auth.jwt_secret.get_secret_value()
    if len(jwt) < 32 or any(p in jwt.lower() for p in PLACEHOLDERS):
        out.append(("error", "jwt_secret", "AUTH_JWT_SECRET must be a random value of 32+ chars"))
    pg = settings.database.password.get_secret_value()
    if len(pg) < 16 or any(p in pg.lower() for p in PLACEHOLDERS):
        out.append(
            ("error", "db_password", "POSTGRES_PASSWORD must be a random value of 16+ chars")
        )
    if not settings.auth.cookie_secure:
        out.append(("error", "cookie_secure", "AUTH_COOKIE_SECURE must be true (HTTPS)"))
    if settings.cors_origins:
        out.append(("warn", "cors", "CORS_ORIGINS is set; production serves the UI on one origin"))
    if settings.log_level == "DEBUG":
        out.append(("warn", "debug_logs", "LOG_LEVEL=DEBUG may log request details"))
    if not settings.auth.idle_timeout_minutes:
        out.append(("warn", "idle_timeout", "AUTH_IDLE_TIMEOUT_MINUTES=0 disables idle sign-out"))
    return out


def enforce_production(settings: Settings) -> None:
    """Raise on any error-level problem when APP_ENV=production."""
    if settings.app_env != "production":
        return
    errors = [m for level, _, m in production_problems(settings) if level == "error"]
    if errors:
        raise RuntimeError("unsafe production settings: " + "; ".join(errors))
