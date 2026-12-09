from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

CV_KINDS = ("raw", "normalized")
POSITION_STATUSES = ("open", "closed")
APPLICATION_SOURCES = ("linkedin", "job_posting", "email", "manual", "referral")
STAGES = (
    "new",
    "needs_review",
    "scored",
    "below_threshold",
    "shortlisted",
    "interview",
    "offer",
    "hired",
    "rejected",
)
SCORING_STATUSES = ("pending", "running", "done", "failed")


def _enum(values: tuple[str, ...], name: str) -> Enum:
    return Enum(*values, name=name)


class User(Base):
    __tablename__ = "user"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String, unique=True)
    password_hash: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Candidate(Base):
    __tablename__ = "candidate"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String)
    email: Mapped[str | None] = mapped_column(String, unique=True)
    phone: Mapped[str] = mapped_column(String)
    linkedin_url: Mapped[str | None] = mapped_column(String, unique=True)
    cv_blob_key: Mapped[str] = mapped_column(String)
    cv_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    cv_kind: Mapped[str] = mapped_column(_enum(CV_KINDS, "cv_kind"))
    cv_uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Position(Base):
    __tablename__ = "position"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String)
    jd_text: Mapped[str] = mapped_column(Text)
    values_profile: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(_enum(POSITION_STATUSES, "position_status"))
    scoring_config: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Application(Base):
    __tablename__ = "application"
    __table_args__ = (UniqueConstraint("candidate_id", "position_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidate.id"))
    position_id: Mapped[int] = mapped_column(ForeignKey("position.id"))
    source: Mapped[str] = mapped_column(
        _enum(APPLICATION_SOURCES, "application_source")
    )
    referrer: Mapped[str | None] = mapped_column(String)
    stage: Mapped[str] = mapped_column(_enum(STAGES, "stage"))
    scoring_status: Mapped[str] = mapped_column(
        _enum(SCORING_STATUSES, "scoring_status")
    )
    scoring_error: Mapped[str | None] = mapped_column(Text)
    score_hard: Mapped[int | None] = mapped_column(Integer)
    score_soft: Mapped[int | None] = mapped_column(Integer)
    score_cultural: Mapped[int | None] = mapped_column(Integer)
    score_rationale: Mapped[dict | None] = mapped_column(JSONB)
    model_version: Mapped[str | None] = mapped_column(String)
    weighted_score: Mapped[float | None] = mapped_column(Float)
    passed: Mapped[bool | None] = mapped_column(Boolean)
    highlights: Mapped[dict | None] = mapped_column(JSONB)
    triage: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class StageEvent(Base):
    __tablename__ = "stage_event"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("application.id"))
    from_stage: Mapped[str | None] = mapped_column(_enum(STAGES, "stage"))
    to_stage: Mapped[str] = mapped_column(_enum(STAGES, "stage"))
    by_user_id: Mapped[int | None] = mapped_column(ForeignKey("user.id"))
    reason: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
