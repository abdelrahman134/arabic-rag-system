"""Final stage: decide ready / needs_review and promote the version to latest."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import func, select

from app.db.models import DocumentVersion, Unit, VersionStatus
from app.ingestion.pipeline import IngestionError, StageContext
from app.ingestion.status import set_status
from app.services.documents import promote_to_latest

# Called with (ctx, demoted_version_ids) after promotion, e.g. to drop old index points.
OnPromote = Callable[[StageContext, list[object]], None]


class FinalizeStage:
    """Sets the final status and flips ``is_latest`` for newer versions."""

    name = "finalize"

    def __init__(self, on_promote: OnPromote | None = None) -> None:
        """Optionally run a callback after promotion (index cleanup)."""
        self.on_promote = on_promote

    def reset(self, ctx: StageContext) -> None:
        """Nothing to clear: promotion is idempotent."""

    def run(self, ctx: StageContext) -> None:
        """Mark ready/needs_review; promote if this is the newest successful version."""
        v = ctx.version
        if v.status is not VersionStatus.EMBEDDING:
            raise IngestionError(f"pipeline incomplete: finalize reached in status {v.status}")
        flagged = ctx.session.scalar(
            select(func.count())
            .select_from(Unit)
            .where(Unit.version_id == v.id, Unit.needs_review.is_(True))
        )
        total = ctx.session.scalar(
            select(func.count()).select_from(Unit).where(Unit.version_id == v.id)
        )
        if flagged:
            set_status(
                v,
                VersionStatus.NEEDS_REVIEW,
                f"{flagged} of {total} unit(s) unreadable after all fallbacks; "
                "readable units are indexed, flagged units are not",
            )
        else:
            set_status(v, VersionStatus.READY)
        newest = ctx.session.scalar(
            select(func.max(DocumentVersion.version_no)).where(
                DocumentVersion.document_id == v.document_id,
                DocumentVersion.status.in_([VersionStatus.READY, VersionStatus.NEEDS_REVIEW]),
            )
        )
        if newest is None or v.version_no >= newest:
            demoted = promote_to_latest(ctx.session, v)
            if self.on_promote is not None:
                self.on_promote(ctx, list(demoted))
