"""Alembic environment: uses DATABASE_URL and the table declarations in app.db.schema."""
from __future__ import annotations

from alembic import context

from app.db import database_url, make_engine
from app.db.schema import metadata

config = context.config


def _configure(**kwargs) -> None:
    context.configure(target_metadata=metadata, compare_type=True, compare_server_default=True, **kwargs)


def run_offline() -> None:
    _configure(url=database_url(), literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:  # called from app.db.migrate with an open connection
        _configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
        return
    schema = context.get_x_argument(as_dictionary=True).get("schema")
    engine = make_engine(schema=schema)
    try:
        with engine.connect() as conn:
            _configure(connection=conn)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
