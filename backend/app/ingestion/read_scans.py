"""Read scanned pages while the language model is off the GPU (ingestion mode, 12 GB cards).

Every image a document needs is read and kept in the OCR cache (``model_output_cache``); nothing
else is stored: the parse runs in a transaction that is rolled back and writes to a temporary
folder. The normal worker (or ``reocr``) then finds every page in the cache. So a crash loses at
most the image that was being read, and a second run continues where the first one stopped.
"""

from __future__ import annotations

import logging
import tempfile
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.db.models import DocumentVersion, VersionStatus
from app.ingestion.ocr import OCREngine
from app.ingestion.pipeline import Stage, StageContext, _rewind
from app.ingestion.stages.parse import ParseStage
from app.ingestion.stages.quality import QualityStage
from app.services.storage import LocalStorage

logger = logging.getLogger(__name__)
DONE = (VersionStatus.READY, VersionStatus.NEEDS_REVIEW, VersionStatus.FAILED)


class _Overlay(LocalStorage):
    """Reads the real storage, writes and deletes only in a temporary folder."""

    def __init__(self, root: Path, base: LocalStorage) -> None:
        super().__init__(root)
        self.base = base

    def local_path(self, key: str) -> Path:
        """The temporary file, or the stored one."""
        own = super().local_path(key)
        return own if own.exists() else self.base.local_path(key)

    def delete_original(self, key: str) -> None:
        """Never: originals belong to the real storage."""
        raise ValueError("read-only")


def waiting_versions(session: Session) -> list[tuple[uuid.UUID, str]]:
    """Uploads that are not finished: waiting, or interrupted by a crash."""
    rows = session.execute(
        select(DocumentVersion.id, DocumentVersion.file_name)
        .where(DocumentVersion.status.not_in(DONE))
        .order_by(DocumentVersion.created_at)
    ).all()
    return [(i, n) for i, n in rows]


def read_version(
    engine: Engine,
    settings: Settings,
    version_id: uuid.UUID,
    ocr: Callable[[], OCREngine],
    stages: Sequence[Stage] | None = None,
) -> None:
    """Fill the OCR cache for one version; the version itself is not changed."""
    base = LocalStorage(settings.storage_root)
    run: list[Any] = list(stages or [ParseStage(), QualityStage(ocr, lambda: None)])
    with tempfile.TemporaryDirectory(prefix="scan-") as tmp, engine.connect() as conn:
        outer = conn.begin()
        try:
            with Session(conn, join_transaction_mode="create_savepoint") as s:
                v = s.get(DocumentVersion, version_id)
                if v is None:
                    raise ValueError(f"unknown version {version_id}")
                if v.status is not VersionStatus.UPLOADED:
                    _rewind(v, "parse")
                ctx = StageContext(s, settings, _Overlay(Path(tmp), base), v)
                for stage in run:
                    stage.reset(ctx)
                    stage.run(ctx)
        finally:
            outer.rollback()
