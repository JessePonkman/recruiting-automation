from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine, make_url
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import Settings


class Base(DeclarativeBase):
    pass


def database_url(raw: str) -> URL:
    """Settings' default URL uses the psycopg2 driver; this project runs psycopg3."""
    return make_url(raw).set(drivername="postgresql+psycopg")


@lru_cache
def session_maker() -> sessionmaker[Session]:
    """Built on first use, so importing the app never connects to the database."""
    return sessionmaker(create_engine(database_url(Settings().DATABASE_URL)))


def get_db() -> Iterator[Session]:
    with session_maker()() as session:
        yield session
