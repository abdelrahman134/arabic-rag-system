"""Assembles the production ingestion pipeline from configured components.

parse -> quality (OCR / vision fallbacks) -> tables (DuckDB) -> chunk -> enrich -> embed
-> finalize (ready / needs_review, promote to latest, flip the index).
Heavy models are created lazily and shared within a worker process.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import sessionmaker

from app.core.settings import Settings
from app.db.session import get_engine
from app.ingestion.enrich import EnrichmentClient
from app.ingestion.model_cache import CachedOCR, CachedVision
from app.ingestion.ocr import Describer, OCREngine, VisionDescriber, build_ocr
from app.ingestion.pipeline import Pipeline, Stage, Throttle
from app.ingestion.stages.finalize import FinalizeStage
from app.ingestion.stages.indexing import ChunkStage, EmbedStage, EnrichStage, promote_in_index
from app.ingestion.stages.parse import ParseStage
from app.ingestion.stages.quality import QualityStage
from app.ingestion.stages.render import RenderStage
from app.ingestion.stages.tables import TablesStage
from app.retrieval.embeddings import Embedder, build_embedder
from app.retrieval.index import QdrantIndex, make_client
from app.services.storage import LocalStorage
from app.workers.jobs import RedisLoadGauge, redis_client

_SHARED: dict[tuple[int, str], Any] = {}


def _shared(settings: Settings, name: str, make: Callable[[], Any]) -> Any:
    """One instance per (settings object, component) in this worker process."""
    key = (id(settings), name)
    if key not in _SHARED:
        _SHARED[key] = make()
    return _SHARED[key]


def _ocr(settings: Settings) -> OCREngine:
    engine: OCREngine = _shared(settings, "ocr", lambda: CachedOCR(build_ocr(settings), settings))
    return engine


def _vision(settings: Settings) -> Describer | None:
    vision: Describer | None = _shared(
        settings,
        "vision",
        lambda: CachedVision(VisionDescriber(settings), settings) if settings.vlm.enabled else None,
    )
    return vision


def _embedder(settings: Settings) -> Embedder:
    embedder: Embedder = _shared(settings, "embedder", lambda: build_embedder(settings))
    return embedder


def _enricher(settings: Settings) -> EnrichmentClient:
    client: EnrichmentClient = _shared(settings, "enricher", lambda: EnrichmentClient(settings))
    return client


def build_index(settings: Settings) -> QdrantIndex:
    """Qdrant index for the configured collection/alias (created if missing)."""
    emb = _embedder(settings)
    index = QdrantIndex(
        make_client(settings), settings.qdrant.collection_alias, settings.qdrant.collection, emb.dim
    )
    index.ensure()
    return index


def build_stages(settings: Settings) -> list[Stage]:
    """The ordered production stages."""
    index = build_index(settings)
    embedder = _embedder(settings)
    return [
        ParseStage(),
        QualityStage(lambda: _ocr(settings), lambda: _vision(settings)),
        TablesStage(),
        ChunkStage(embedder),
        EnrichStage(_enricher(settings)),
        EmbedStage(embedder, index),
        RenderStage(),
        FinalizeStage(on_promote=promote_in_index(index)),
    ]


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
