"""incremental ingestion: stage fingerprints and model output cache

Revision ID: 9c2d4e1f7a10
Revises: 173b8ae62ad9
Create Date: 2026-11-30 15:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "9c2d4e1f7a10"
down_revision: Union[str, Sequence[str], None] = "173b8ae62ad9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "ingest_jobs",
        sa.Column("stage_fingerprints", JSON, nullable=False, server_default=sa.text("'{}'")),
    )
    op.create_table(
        "model_output_cache",
        sa.Column("key", sa.String(length=64), primary_key=True),
        sa.Column("engine", sa.String(length=256), nullable=False),
        sa.Column("output", JSON, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("model_output_cache")
    op.drop_column("ingest_jobs", "stage_fingerprints")
