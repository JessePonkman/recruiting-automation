import json

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

import app.models  # noqa: F401  (registers the tables on Base.metadata)
from app.db import Base

TABLES = {"user", "candidate", "position", "application", "stage_event"}


def _tables(engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def _enum_types(engine) -> set[str]:
    with engine.connect() as conn:
        return set(
            conn.execute(
                text("SELECT typname FROM pg_type WHERE typtype = 'e'")
            ).scalars()
        )


def test_upgrade_head_creates_all_tables_and_enums(empty_database, alembic_cfg):
    command.upgrade(alembic_cfg(empty_database), "head")

    assert TABLES <= _tables(empty_database)
    assert len(_enum_types(empty_database)) == 5


def test_downgrade_base_removes_all_tables_and_enums(empty_database, alembic_cfg):
    cfg = alembic_cfg(empty_database)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")

    assert _tables(empty_database) == {"alembic_version"}
    assert _enum_types(empty_database) == set()


def test_models_match_migrated_schema(empty_database, alembic_cfg):
    command.upgrade(alembic_cfg(empty_database), "head")

    with empty_database.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)

    assert diff == []


# ---------------------------------------------------------------------------
# Step 1: needs_review enum value and triage JSONB column
# ---------------------------------------------------------------------------


def test_upgrade_adds_needs_review_to_stage_enum(empty_database, alembic_cfg):
    """After migration 0002, 'needs_review' must appear in the stage enum values.

    RED failure: needs_review is absent because migration 0002 does not exist yet.
    """
    command.upgrade(alembic_cfg(empty_database), "head")

    with empty_database.connect() as conn:
        values = (
            conn.execute(text("SELECT unnest(enum_range(NULL::stage))")).scalars().all()
        )

    assert "needs_review" in values, (
        f"needs_review not found in stage enum. Current values: {values}"
    )


def test_needs_review_application_with_triage_roundtrips(empty_database, alembic_cfg):
    """After migration 0002, an application row with stage='needs_review' and a
    JSONB triage dict can be inserted and read back intact.

    RED failure: either the enum value or the triage column does not exist yet.
    """
    command.upgrade(alembic_cfg(empty_database), "head")

    triage_payload = json.dumps({"outcome": "needs_review", "filters": []})
    with empty_database.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO \"user\" (email, password_hash) VALUES ('u@test.com', 'x')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO candidate"
                " (full_name, phone, cv_blob_key, cv_sha256, cv_kind, cv_uploaded_at)"
                " VALUES ('T', '', 'k', 'h', 'raw', NOW())"
            )
        )
        conn.execute(
            text(
                "INSERT INTO position"
                " (title, jd_text, values_profile, status, scoring_config)"
                " VALUES ('T', '', '', 'open', '{}')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO application"
                " (candidate_id, position_id, source, stage, scoring_status, triage)"
                " VALUES (1, 1, 'manual', 'needs_review', 'done', :triage)"
            ),
            {"triage": triage_payload},
        )
        triage_back = conn.execute(
            text("SELECT triage FROM application WHERE id = 1")
        ).scalar()

    assert triage_back is not None, "triage column is NULL after insert"
    # psycopg3 returns a Python dict for JSONB columns; psycopg2 returns a string.
    parsed = triage_back if isinstance(triage_back, dict) else json.loads(triage_back)
    assert parsed["outcome"] == "needs_review"
    assert parsed["filters"] == []


def test_upgrade_allows_null_triage_on_existing_rows(empty_database, alembic_cfg):
    """The triage column is nullable=True, so rows that existed before 0002 keep NULL triage.

    If the column were mistakenly created as NOT NULL (nullable=False mutant at
    migrations/versions/0002_triage.py:41), PostgreSQL would reject the ALTER TABLE
    ADD COLUMN when the table already has rows and no DEFAULT is provided.
    """
    cfg = alembic_cfg(empty_database)
    command.upgrade(cfg, "0001")  # migrate to just before the triage column is added

    # Insert a live application row (no triage column exists yet).
    with empty_database.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO \"user\" (email, password_hash) VALUES ('u@test.com', 'x')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO candidate"
                " (full_name, phone, cv_blob_key, cv_sha256, cv_kind, cv_uploaded_at)"
                " VALUES ('T', '', 'k', 'h', 'raw', NOW())"
            )
        )
        conn.execute(
            text(
                "INSERT INTO position"
                " (title, jd_text, values_profile, status, scoring_config)"
                " VALUES ('T', '', '', 'open', '{}')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO application"
                " (candidate_id, position_id, source, stage, scoring_status)"
                " VALUES (1, 1, 'manual', 'new', 'pending')"
            )
        )

    # Upgrading to head (adds the nullable triage column) must not raise.
    command.upgrade(cfg, "head")

    # The existing row's triage is NULL — not a constraint violation.
    with empty_database.connect() as conn:
        triage_val = conn.execute(
            text("SELECT triage FROM application WHERE id = 1")
        ).scalar()
    assert triage_val is None, (
        f"Expected NULL triage for pre-existing row after upgrade, got {triage_val!r}"
    )
