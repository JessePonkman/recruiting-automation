import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.config import Settings
from app.db import database_url

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _server_url():
    """The compose Postgres from Settings.DATABASE_URL."""
    return database_url(Settings().DATABASE_URL)


def _alembic_config(engine) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option(
        "sqlalchemy.url",
        engine.url.render_as_string(hide_password=False).replace("%", "%%"),
    )
    return cfg


@contextmanager
def _temp_database():
    """Create a uniquely named database on the compose server, yield its engine, drop it afterwards."""
    name = f"test_{uuid.uuid4().hex[:12]}"
    admin = create_engine(_server_url(), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    engine = create_engine(_server_url().set(database=name))
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def alembic_cfg():
    """Returns a function giving an Alembic config for an engine's database."""
    return _alembic_config


@pytest.fixture
def empty_database():
    with _temp_database() as engine:
        yield engine


@pytest.fixture(scope="session")
def migrated_engine():
    """One uniquely named database per test session, migrated to head."""
    with _temp_database() as engine:
        command.upgrade(_alembic_config(engine), "head")
        yield engine


@pytest.fixture
def conn(migrated_engine):
    """A connection whose work is rolled back after each test."""
    with migrated_engine.connect() as connection:
        trans = connection.begin()
        yield connection
        trans.rollback()
