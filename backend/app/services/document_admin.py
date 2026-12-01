"""Document management operations used by the API: visibility, delete, re-process.

The vector index is passed in (a ``QdrantIndex`` in production, a fake in tests).
"""

from __future__ import annotations

import uuid
from typing import Protocol

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentVersion, IngestJob, Role
from app.ingestion.fingerprint import STAGE_ORDER
from app.services.storage import Storage, derived_prefix


class VectorIndex(Protocol):
    """The index operations document management needs."""

    def delete_version(self, version_id: uuid.UUID) -> None:
        """Remove every point of a version."""
        ...

    def set_roles(self, document_id: uuid.UUID, role_ids: list[int]) -> None:
        """Rewrite allowed_role_ids on all of a document's points."""
        ...


def set_visibility(
    session: Session, index: VectorIndex, doc: Document, roles: list[Role]
) -> tuple[list[str], list[str]]:
    """Change which roles see a document: database first, then every chunk payload.

    The payload update runs before the transaction commits; if it fails the request fails
    and the database change is rolled back, so the two never disagree for long.
    Returns (before, after) role names.
    """
    before = sorted(r.name for r in doc.roles)
    doc.roles = roles
    session.flush()
    index.set_roles(doc.id, sorted(r.id for r in roles))
    return before, sorted(r.name for r in roles)


def delete_document(session: Session, storage: Storage, index: VectorIndex, doc: Document) -> int:
    """Hard delete: index points, derived files (images, DuckDB), originals, rows.

    Deleted means gone for classified data; the audit log keeps the metadata. Returns
    the number of versions removed.
    """
    versions = list(doc.versions)
    for v in versions:
        index.delete_version(v.id)  # first: answers stop using it immediately
    for v in versions:
        storage.delete_prefix(derived_prefix(v.id))
        other = session.scalar(
            select(DocumentVersion.id).where(
                DocumentVersion.storage_key == v.storage_key, DocumentVersion.id != v.id
            )
        )
        if other is None:
            storage.delete_original(v.storage_key)
    doc_id = doc.id
    session.expunge(doc)
    # ON DELETE CASCADE in the schema removes versions, units, chunks, tables, roles
    session.execute(delete(Document).where(Document.id == doc_id))
    session.flush()
    return len(versions)


def mark_for_reprocess(session: Session, version: DocumentVersion, from_stage: str) -> None:
    """Make the next pipeline run start at ``from_stage`` (later stages re-run too).

    Stage outputs before ``from_stage`` are kept (their fingerprints still match);
    OCR / vision outputs are cached by image hash, so re-parsing does not repeat them.
    """
    if from_stage not in STAGE_ORDER:
        raise ValueError(f"unknown stage {from_stage!r}; one of {list(STAGE_ORDER)}")
    job = session.scalar(select(IngestJob).where(IngestJob.version_id == version.id))
    if job is None:
        return  # never processed: a normal run starts at the beginning
    i = STAGE_ORDER.index(from_stage)
    job.stage_fingerprints = {
        k: v for k, v in (job.stage_fingerprints or {}).items() if k in STAGE_ORDER[:i]
    }
    job.completed_stage = STAGE_ORDER[i - 1] if i else None
    job.finished_at = None
    session.flush()
