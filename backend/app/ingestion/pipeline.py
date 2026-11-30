"""Resumable, idempotent ingestion pipeline.

A pipeline is an ordered list of stages. Each stage:
  * ``reset(ctx)`` deletes whatever that stage wrote before (so re-running is safe), and
  * ``run(ctx)`` does the work and may change the version status.
``ingest_jobs.completed_stage`` records progress; a restarted job resumes after it.
Before each stage the pipeline yields to chat load (CLAUDE.md §12: chat has priority).
Failures mark the version ``failed`` with a clear reason; they never crash a batch.
"""

from __future__ import annotations

import logging
import time
import traceback
import uuid
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.db.models import DocumentVersion, IngestJob, IngestRun, VersionStatus
from app.ingestion.status import set_status
from app.services.storage import Storage

logger = logging.getLogger(__name__)


class IngestionError(Exception):
    """An expected, user-explainable failure (corrupt file, wrong password, ...)."""


@dataclass
class StageContext:
    """Everything a stage needs."""

    session: Session
    settings: Settings
    storage: Storage
    version: DocumentVersion
    stats: Counter[str] = field(default_factory=Counter)


class Stage(Protocol):
    """One pipeline step."""

    name: str

    def reset(self, ctx: StageContext) -> None:
        """Delete this stage's previous outputs for ``ctx.version``."""
        ...

    def run(self, ctx: StageContext) -> None:
        """Do the work."""
        ...


class LoadGauge(Protocol):
    """Reports current chat load (number of in-flight chat requests)."""

    def chat_inflight(self) -> int:
        """In-flight chat requests right now."""
        ...


@dataclass
class Throttle:
    """Wait between stages while chat load is above the configured threshold."""

    gauge: LoadGauge | None
    threshold: int
    poll_s: float = 2.0
    max_wait_s: float = 600.0
    sleep: Callable[[float], None] = time.sleep

    def wait(self) -> float:
        """Block while chat is busy (bounded); return seconds waited."""
        if self.gauge is None or self.threshold <= 0:
            return 0.0
        waited = 0.0
        while self.gauge.chat_inflight() > self.threshold and waited < self.max_wait_s:
            self.sleep(self.poll_s)
            waited += self.poll_s
        return waited


class Pipeline:
    """Runs stages for one document version."""

    def __init__(
        self,
        stages: Sequence[Stage],
        settings: Settings,
        storage: Storage,
        session_factory: Callable[[], Session],
        throttle: Throttle | None = None,
    ) -> None:
        """Create a pipeline."""
        names = [s.name for s in stages]
        if len(set(names)) != len(names):
            raise ValueError(f"duplicate stage names: {names}")
        self.stages = list(stages)
        self.settings = settings
        self.storage = storage
        self.session_factory = session_factory
        self.throttle = throttle or Throttle(None, 0)

    @staticmethod
    def _merge_run_stats(session: Session, run_id: uuid.UUID | None, stats: Counter[str]) -> None:
        """Add this job's counters (LLM calls/tokens, OCR pages, ...) to its ingestion run."""
        if run_id is None or not stats:
            return
        run = session.get(IngestRun, run_id, with_for_update=True)
        if run is None:
            return
        merged = dict(run.stats or {})
        totals = dict(merged.get("totals", {}))
        for key, value in stats.items():
            totals[key] = totals.get(key, 0) + value
        merged["totals"] = totals
        run.stats = merged

    def run(self, version_id: uuid.UUID, run_id: uuid.UUID | None = None) -> VersionStatus:
        """Process (or resume) a version. Returns its final status."""
        session = self.session_factory()
        try:
            version = session.get(DocumentVersion, version_id)
            if version is None:
                raise ValueError(f"unknown version {version_id}")
            job = session.scalar(select(IngestJob).where(IngestJob.version_id == version_id))
            if job is None:
                job = IngestJob(version_id=version_id, run_id=run_id, attempts=0, timings_ms={})
                session.add(job)
            if (
                version.status
                in (VersionStatus.READY, VersionStatus.FAILED, VersionStatus.NEEDS_REVIEW)
                and job.completed_stage is None
            ):
                set_status(version, VersionStatus.PARSING, "re-processing")
            job.attempts += 1
            job.error = None
            job.started_at = job.started_at or datetime.now(UTC)
            session.commit()

            names = [s.name for s in self.stages]
            start = names.index(job.completed_stage) + 1 if job.completed_stage in names else 0
            ctx = StageContext(session, self.settings, self.storage, version)
            for stage in self.stages[start:]:
                waited = self.throttle.wait()
                if waited:
                    ctx.stats["throttle_wait_s"] += int(waited)
                t0 = time.perf_counter()
                stage.reset(ctx)
                stage.run(ctx)
                job.completed_stage = stage.name
                timings = dict(job.timings_ms or {})
                timings[stage.name] = int((time.perf_counter() - t0) * 1000)
                job.timings_ms = timings
                session.commit()
                if version.status is VersionStatus.FAILED:
                    break
            job.finished_at = datetime.now(UTC)
            self._merge_run_stats(session, job.run_id, ctx.stats)
            session.commit()
            return version.status
        except Exception as exc:  # record and continue with the next file
            session.rollback()
            reason = (
                str(exc)
                if isinstance(exc, IngestionError)
                else (f"internal error: {type(exc).__name__}: {exc}")
            )
            logger.error(
                "ingestion failed", extra={"version_id": str(version_id), "reason": reason}
            )
            version = session.get(DocumentVersion, version_id)
            job = session.scalar(select(IngestJob).where(IngestJob.version_id == version_id))
            if version is not None:
                version.status = VersionStatus.FAILED  # forced: failure is always allowed
                version.status_reason = reason
                version.processed_at = datetime.now(UTC)
            if job is not None:
                job.error = traceback.format_exc()[-4000:]
                job.completed_stage = None  # a retry starts from scratch
                job.finished_at = datetime.now(UTC)
            session.commit()
            return VersionStatus.FAILED
        finally:
            session.close()
