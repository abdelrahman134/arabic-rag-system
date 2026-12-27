"""RQ integration: the ``ingest`` queue, chat-load gauge and night-mode window."""

from __future__ import annotations

import uuid
from datetime import datetime, time

from redis import Redis
from rq import Queue

from app.core.settings import Settings, get_settings

INGEST_QUEUE = "ingest"
CHAT_INFLIGHT_KEY = "chat:inflight"  # incremented/decremented by the chat API (Phase 5)


class RedisLoadGauge:
    """Reads the number of in-flight chat requests from Redis."""

    def __init__(self, redis: Redis) -> None:
        """Wrap a Redis client."""
        self.redis = redis

    def chat_inflight(self) -> int:
        """Current in-flight chat requests (0 if the key is missing)."""
        value = self.redis.get(CHAT_INFLIGHT_KEY)
        return int(value) if value is not None else 0


def parse_window(window: str) -> tuple[time, time]:
    """Parse ``"22:00-06:00"`` into (start, end)."""
    start, end = (time.fromisoformat(x.strip()) for x in window.split("-", 1))
    return start, end


def in_window(now: datetime, window: str) -> bool:
    """Whether ``now`` falls inside the (possibly overnight) window."""
    start, end = parse_window(window)
    t = now.time()
    return start <= t < end if start < end else (t >= start or t < end)


def redis_client(settings: Settings | None = None) -> Redis:
    """Redis client from settings."""
    return Redis.from_url((settings or get_settings()).redis_url)


def ingest_queue(settings: Settings | None = None) -> Queue:
    """The low-priority ingestion queue."""
    return Queue(INGEST_QUEUE, connection=redis_client(settings), default_timeout=3600)


def process_version_job(version_id: str, run_id: str | None = None) -> str:
    """RQ entry point: process one document version; returns its final status."""
    from app.ingestion.factory import build_pipeline  # heavy imports only in the worker

    pipeline = build_pipeline(get_settings())
    status = pipeline.run(uuid.UUID(version_id), uuid.UUID(run_id) if run_id else None)
    return status.value


def enqueue_version(
    version_id: uuid.UUID, run_id: uuid.UUID | None = None, settings: Settings | None = None
) -> str:
    """Enqueue processing; the job id is derived from the version so it is enqueued once."""
    job = ingest_queue(settings).enqueue(
        process_version_job,
        str(version_id),
        str(run_id) if run_id else None,
        job_id=f"ingest-{version_id}",
    )
    return str(job.id)


def requeue_unfinished(settings: Settings) -> list[str]:
    """Put uploads back in the queue that a crash or a restart left behind.

    Only when no other worker is alive: a version must never be processed twice at once.
    """
    from rq import Worker

    from app.db.session import session_scope
    from app.ingestion.read_scans import waiting_versions

    queue = ingest_queue(settings)
    if Worker.all(queue=queue):
        return []
    queued = set(queue.job_ids)
    with session_scope(settings) as s:
        lost = [i for i, _ in waiting_versions(s) if f"ingest-{i}" not in queued]
    for i in lost:
        enqueue_version(i, settings=settings)
    return [str(i) for i in lost]
