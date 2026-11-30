"""Assembles the production ingestion pipeline from configured components.

Stages are added as they are implemented in Phase 2 (parse -> quality/OCR -> tables ->
chunk -> enrich -> embed -> finalize). Until the full chain exists, building the pipeline
fails loudly rather than producing partially processed documents.
"""

from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.ingestion.pipeline import Pipeline, Stage, Throttle
from app.services.storage import LocalStorage
from app.workers.jobs import RedisLoadGauge, redis_client


def build_stages(settings: Settings) -> list[Stage]:
    """The ordered production stages."""
    raise NotImplementedError("ingestion stages are added in Phase 2 steps 2-6")


def build_pipeline(settings: Settings) -> Pipeline:
    """Pipeline with storage, DB sessions and chat-load throttling from settings."""
    return Pipeline(
        build_stages(settings),
        settings,
        LocalStorage(settings.storage_root),
        sessionmaker(bind=get_engine(settings), expire_on_commit=False),
        Throttle(
            RedisLoadGauge(redis_client(settings)),
            settings.concurrency.ingest_pause_when_chat_inflight_over,
        ),
    )
