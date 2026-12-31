"""FastAPI application (Phase 5). Run: ``uvicorn app.api.main:app``.

All routes are under ``/api``; OpenAPI docs at ``/api/docs``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text, update
from sqlalchemy.orm import sessionmaker

from app.api import admin, auth, chat, documents, evaluation, quality, ssb_import, users
from app.api.admin import apply_stored_settings
from app.api.services import Services, production_services
from app.core.bootstrap import bootstrap
from app.core.settings import Settings, get_settings
from app.db.models import EvalRun
from app.db.session import get_engine
from app.services.audit import audit
from app.services.document_admin import purge_expired
from app.services.rbac import seed_rbac

logger = logging.getLogger(__name__)


PURGE_EVERY_S = 3600


def purge_trash_once(app: FastAPI) -> int:
    """Permanently delete documents whose trash retention has passed (audited)."""
    settings: Settings = app.state.settings
    svc: Services = app.state.services
    with sessionmaker(bind=get_engine(settings), expire_on_commit=False)() as s:
        done = purge_expired(s, svc.storage, svc.index(), settings.trash_retention_days)
        for doc_id, title in done:
            audit(
                s,
                "document_purged",
                username="system",
                target_type="document",
                target_id=doc_id,
                details={"title": title, "retention_days": settings.trash_retention_days},
            )
        s.commit()
    return len(done)


async def _purge_loop(app: FastAPI) -> None:
    """At start and then hourly; failures are logged and retried next time."""
    while True:
        try:
            n = await asyncio.to_thread(purge_trash_once, app)
            if n:
                logger.info("trash purged", extra={"documents": n})
        except Exception:
            logger.exception("trash purge failed")
        await asyncio.sleep(PURGE_EVERY_S)


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    """Build the app; tests pass their own settings and fake services."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if not settings.auth.jwt_secret.get_secret_value():
            raise RuntimeError("AUTH_JWT_SECRET must be set before starting the API")
        bootstrap(settings)
        with sessionmaker(bind=get_engine(settings))() as s:
            seed_rbac(s)
            apply_stored_settings(s, settings)
            # runs execute in API threads: a restart leaves them orphaned
            s.execute(
                update(EvalRun)
                .where(EvalRun.status.in_(["queued", "running"]))
                .values(status="interrupted", error="API restarted during the run")
            )
            s.commit()
        purger = asyncio.create_task(_purge_loop(app))
        yield
        purger.cancel()

    app = FastAPI(
        title="Arabic/English RAG knowledge assistant",
        version="0.5.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.services = services or production_services(settings)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    for r in (
        auth.router,
        users.router,
        documents.router,
        chat.router,
        evaluation.router,
        admin.router,
        quality.router,
        ssb_import.router,
    ):
        app.include_router(r, prefix="/api")

    @app.get("/api/health", tags=["health"])
    def health(request: Request) -> JSONResponse:
        """Liveness + database reachability (used by the compose health check)."""
        checks: dict[str, Any] = {}
        try:
            with get_engine(request.app.state.settings).connect() as c:
                c.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:  # report, don't raise: health must answer
            checks["database"] = f"error: {type(exc).__name__}"
        ok = all(v == "ok" for v in checks.values())
        return JSONResponse(
            {"status": "ok" if ok else "degraded", **checks}, status_code=200 if ok else 503
        )

    return app


def __getattr__(name: str) -> Any:
    """``app.api.main:app`` builds the production app lazily (not at import in tests)."""
    if name == "app":
        return create_app()
    raise AttributeError(name)
