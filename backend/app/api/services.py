"""Process-wide services the API uses, created lazily (heavy models load on first use).

Tests replace them with fakes through :class:`Services`; production wiring is in
:func:`production_services`.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.settings import Settings
from app.services.document_admin import VectorIndex
from app.services.storage import LocalStorage, Storage

logger = logging.getLogger(__name__)


class AnswerPipeline(Protocol):
    """What the chat API needs from the query pipeline (Phase 4 ``QueryPipeline``)."""

    def answer(
        self,
        question: str,
        role_ids: list[int],
        history: list[tuple[str, str]] | None = None,
        previous_language: str | None = None,
    ) -> Any:
        """Answer one question as a user with ``role_ids``."""
        ...

    @property
    def model_label(self) -> str:
        """Provider + model, stored with each answer."""
        ...


class QueueFull(Exception):
    """More chat requests are waiting than ``CONCURRENCY_CHAT_QUEUE_MAX``."""


class ChatLimiter:
    """At most ``max_inflight`` answers run at once; up to ``queue_max`` wait in line.

    The in-flight count is mirrored to Redis (``chat:inflight``) so ingestion workers can
    throttle themselves when chat load is high (CLAUDE.md §12).
    """

    def __init__(
        self, max_inflight: int, queue_max: int, gauge: Callable[[int], None] | None = None
    ) -> None:
        """Create a limiter (``gauge`` receives the in-flight count on every change)."""
        self.max_inflight, self.queue_max = max_inflight, queue_max
        self._sem = asyncio.Semaphore(max_inflight)
        self.inflight = 0
        self.waiting = 0
        self._gauge = gauge

    def _publish(self) -> None:
        if self._gauge is not None:
            try:
                self._gauge(self.inflight)
            except Exception:  # the gauge is advisory; chat must not fail because of it
                logger.warning("chat gauge update failed", exc_info=True)

    def position(self) -> int:
        """Requests currently waiting (0 when a slot is free)."""
        return self.waiting

    @asynccontextmanager
    async def slot(self) -> Any:
        """Wait for a slot (raise :class:`QueueFull` when the line is too long)."""
        if self._sem.locked() and self.waiting >= self.queue_max:
            raise QueueFull
        self.waiting += 1
        try:
            await self._sem.acquire()
        finally:
            self.waiting -= 1
        self.inflight += 1
        self._publish()
        try:
            yield
        finally:
            self.inflight -= 1
            self._sem.release()
            self._publish()


@dataclass
class Services:
    """Injectable dependencies of the API."""

    storage: Storage
    index_factory: Callable[[], VectorIndex]
    enqueue: Callable[[uuid.UUID], str | None]
    pipeline_factory: Callable[[], AnswerPipeline]
    limiter: ChatLimiter
    # starts an evaluation run (run id, the starter's role ids); production: a thread
    eval_starter: Callable[[Services, uuid.UUID, list[int]], None] | None = None
    _index: VectorIndex | None = field(default=None, repr=False)
    _pipeline: AnswerPipeline | None = field(default=None, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def index(self) -> VectorIndex:
        """The vector index (created on first use)."""
        with self._lock:
            if self._index is None:
                self._index = self.index_factory()
            return self._index

    def start_eval(self, run_id: uuid.UUID, role_ids: list[int]) -> None:
        """Start a queued evaluation run."""
        if self.eval_starter is not None:
            self.eval_starter(self, run_id, role_ids)

    def pipeline(self) -> AnswerPipeline:
        """The answer pipeline (models load on first use)."""
        with self._lock:
            if self._pipeline is None:
                self._pipeline = self.pipeline_factory()
            return self._pipeline


def production_services(settings: Settings) -> Services:
    """Real wiring: local storage, Qdrant, RQ ingestion queue, Phase 4 pipeline."""

    def index_factory() -> VectorIndex:
        from app.ingestion.factory import build_index

        return build_index(settings)

    def enqueue(version_id: uuid.UUID) -> str | None:
        from app.workers.jobs import enqueue_version

        return enqueue_version(version_id, settings=settings)

    def pipeline_factory() -> AnswerPipeline:
        from sqlalchemy.orm import sessionmaker

        from app.db.session import get_engine
        from app.generation.pipeline import QueryPipeline
        from app.retrieval.build import build_retriever

        return QueryPipeline(
            settings,
            build_retriever(settings),
            sessionmaker(bind=get_engine(settings), expire_on_commit=False),
            LocalStorage(settings.storage_root),
        )

    def gauge(n: int) -> None:
        from app.workers.jobs import CHAT_INFLIGHT_KEY, redis_client

        redis_client(settings).set(CHAT_INFLIGHT_KEY, n, ex=600)

    def eval_starter(svc: Services, run_id: uuid.UUID, role_ids: list[int]) -> None:
        from sqlalchemy.orm import sessionmaker

        from app.db.session import get_engine
        from app.services.evaluation import run_evaluation

        factory = sessionmaker(bind=get_engine(settings), expire_on_commit=False)
        threading.Thread(
            target=lambda: run_evaluation(factory, svc.pipeline(), run_id, role_ids),
            name=f"eval-{run_id}",
            daemon=True,
        ).start()

    return Services(
        storage=LocalStorage(settings.storage_root),
        index_factory=index_factory,
        enqueue=enqueue,
        pipeline_factory=pipeline_factory,
        limiter=ChatLimiter(
            settings.concurrency.chat_max_inflight, settings.concurrency.chat_queue_max, gauge
        ),
        eval_starter=eval_starter,
    )
