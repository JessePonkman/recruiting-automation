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
