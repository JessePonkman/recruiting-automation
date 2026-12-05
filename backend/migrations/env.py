from alembic import context
from sqlalchemy import create_engine

import app.models  # noqa: F401  (registers the tables on Base.metadata)
from app.config import Settings
from app.db import Base, database_url


def run_migrations_online() -> None:
    url = context.config.get_main_option("sqlalchemy.url") or Settings().DATABASE_URL
    engine = create_engine(database_url(url))
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations_online()
