"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-12-05

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENUMS = {
    "cv_kind": ("raw", "normalized"),
    "position_status": ("open", "closed"),
    "application_source": ("linkedin", "job_posting", "email", "manual", "referral"),
    "stage": (
        "new",
        "scored",
        "below_threshold",
        "shortlisted",
        "interview",
        "offer",
        "hired",
        "rejected",
    ),
    "scoring_status": ("pending", "running", "done", "failed"),
}


def _enum(name: str) -> postgresql.ENUM:
    return postgresql.ENUM(*ENUMS[name], name=name)


def upgrade() -> None:
    op.create_table(
        "user",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_table(
        "candidate",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("full_name", sa.String(), nullable=False),
        sa.Column("email", sa.String(), nullable=True, unique=True),
        sa.Column("phone", sa.String(), nullable=False),
        sa.Column("linkedin_url", sa.String(), nullable=True, unique=True),
        sa.Column("cv_blob_key", sa.String(), nullable=False),
        sa.Column("cv_sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("cv_kind", _enum("cv_kind"), nullable=False),
        sa.Column("cv_uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_table(
        "position",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("jd_text", sa.Text(), nullable=False),
        sa.Column("values_profile", sa.Text(), nullable=False),
        sa.Column("status", _enum("position_status"), nullable=False),
        sa.Column("scoring_config", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_table(
        "application",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "candidate_id", sa.Integer(), sa.ForeignKey("candidate.id"), nullable=False
        ),
        sa.Column(
            "position_id", sa.Integer(), sa.ForeignKey("position.id"), nullable=False
        ),
        sa.Column("source", _enum("application_source"), nullable=False),
        sa.Column("referrer", sa.String(), nullable=True),
        sa.Column("stage", _enum("stage"), nullable=False),
        sa.Column("scoring_status", _enum("scoring_status"), nullable=False),
        sa.Column("scoring_error", sa.Text(), nullable=True),
        sa.Column("score_hard", sa.Integer(), nullable=True),
        sa.Column("score_soft", sa.Integer(), nullable=True),
        sa.Column("score_cultural", sa.Integer(), nullable=True),
        sa.Column("score_rationale", postgresql.JSONB(), nullable=True),
        sa.Column("model_version", sa.String(), nullable=True),
        sa.Column("weighted_score", sa.Float(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("highlights", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("candidate_id", "position_id"),
    )
    op.create_table(
        "stage_event",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "application_id",
            sa.Integer(),
            sa.ForeignKey("application.id"),
            nullable=False,
        ),
        sa.Column("from_stage", _enum("stage"), nullable=True),
        sa.Column("to_stage", _enum("stage"), nullable=False),
        sa.Column("by_user_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    for table in ("stage_event", "application", "position", "candidate", "user"):
        op.drop_table(table)
    bind = op.get_bind()
    for name in ENUMS:
        postgresql.ENUM(name=name).drop(bind)
