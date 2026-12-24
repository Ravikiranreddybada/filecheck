"""Alembic env: the URL comes from app settings (DATABASE_URL), the tables from app.models."""
from alembic import context

from app import models  # noqa: F401 - registers the tables
from app.core.db import Base, get_engine

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    from app.core.config import get_settings

    context.configure(url=get_settings().database_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    with get_engine().connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
