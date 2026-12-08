"""Add needs_review stage value and application.triage column

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Stage enum values after downgrade (original set, without needs_review)
_OLD_STAGE_VALUES = (
    "new",
    "scored",
    "below_threshold",
    "shortlisted",
    "interview",
    "offer",
    "hired",
    "rejected",
)


def upgrade() -> None:
    # ALTER TYPE ADD VALUE is allowed in a transaction on PostgreSQL 12+.
    # The new value cannot be used in the same transaction (no row insertions here),
    # so running within the migration transaction is safe and avoids the
    # "type does not exist yet" problem that a separate connection would see.
    op.execute(
        sa.text("ALTER TYPE stage ADD VALUE IF NOT EXISTS 'needs_review' AFTER 'new'")
    )
    op.add_column("application", sa.Column("triage", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    # Move needs_review rows back to new before dropping the enum value.
    op.execute(
        sa.text("UPDATE application SET stage = 'new' WHERE stage = 'needs_review'")
    )
    op.execute(
        sa.text(
            "UPDATE stage_event SET from_stage = 'new' WHERE from_stage = 'needs_review'"
        )
    )
    op.execute(
        sa.text(
            "UPDATE stage_event SET to_stage = 'new' WHERE to_stage = 'needs_review'"
        )
    )

    op.drop_column("application", "triage")

    # Recreate the stage enum without needs_review.
    # PostgreSQL does not support DROP VALUE; we must recreate the type.
    op.execute(
        sa.text(
            "ALTER TABLE application ALTER COLUMN stage TYPE varchar USING stage::varchar"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE stage_event"
            " ALTER COLUMN from_stage TYPE varchar USING from_stage::varchar"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE stage_event"
            " ALTER COLUMN to_stage TYPE varchar USING to_stage::varchar"
        )
    )

    op.execute(sa.text("DROP TYPE stage"))

    values_sql = ", ".join(f"'{v}'" for v in _OLD_STAGE_VALUES)
    op.execute(sa.text(f"CREATE TYPE stage AS ENUM ({values_sql})"))

    op.execute(
        sa.text(
            "ALTER TABLE application ALTER COLUMN stage TYPE stage USING stage::stage"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE stage_event"
            " ALTER COLUMN from_stage TYPE stage USING from_stage::stage"
        )
    )
    op.execute(
        sa.text(
            "ALTER TABLE stage_event"
            " ALTER COLUMN to_stage TYPE stage USING to_stage::stage"
        )
    )
