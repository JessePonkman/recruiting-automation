from sqlalchemy import make_url
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def database_url(raw: str) -> URL:
    """Settings' default URL uses the psycopg2 driver; this project runs psycopg3."""
    return make_url(raw).set(drivername="postgresql+psycopg")
