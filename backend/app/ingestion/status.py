"""Document-version status machine (CLAUDE.md §5.1).

uploaded -> parsing -> [ocr] -> chunking -> embedding -> ready | needs_review
Any processing state may go to failed or needs_review. Terminal states, and processing
states of an interrupted job, may restart at parsing (re-process). ``needs_review`` as a
final state means: readable units are indexed, unreadable units are flagged and NOT
indexed.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.db.models import DocumentVersion, VersionStatus

S = VersionStatus
_PROCESSING = {S.PARSING, S.OCR, S.CHUNKING, S.EMBEDDING}
ALLOWED: dict[VersionStatus, set[VersionStatus]] = {
    S.UPLOADED: {S.PARSING, S.FAILED},
    S.PARSING: {S.OCR, S.CHUNKING, S.FAILED, S.NEEDS_REVIEW},
    # an interrupted job may restart at parsing when its earlier stages are stale
    S.OCR: {S.CHUNKING, S.FAILED, S.NEEDS_REVIEW, S.PARSING},
    S.CHUNKING: {S.EMBEDDING, S.FAILED, S.NEEDS_REVIEW, S.PARSING},
    S.EMBEDDING: {S.READY, S.NEEDS_REVIEW, S.FAILED, S.PARSING},
    S.READY: {S.PARSING},
    S.FAILED: {S.PARSING},
    S.NEEDS_REVIEW: {S.PARSING},
}


class InvalidTransitionError(ValueError):
    """Raised for a status change the state machine does not allow."""


def set_status(version: DocumentVersion, new: VersionStatus, reason: str | None = None) -> None:
    """Move ``version`` to ``new`` (same-state calls are no-ops, for resumed jobs)."""
    old = version.status
    if new == old:
        return
    if new not in ALLOWED[old]:
        raise InvalidTransitionError(f"{old.value} -> {new.value} not allowed")
    version.status = new
    version.status_reason = reason
    if new in (S.READY, S.FAILED, S.NEEDS_REVIEW):
        version.processed_at = datetime.now(UTC)


def is_processing(status: VersionStatus) -> bool:
    """Whether a version is mid-pipeline."""
    return status in _PROCESSING
