"""Run Alembic migrations from code (start-up, tests, scripts) on an existing engine or connection.

Command line equivalent: `alembic -c backend/alembic.ini upgrade head`.
"""
from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional, Union

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
MIGRATION_LOCK = 72_014_001  # pg_advisory_xact_lock key: one process migrates at a time


def alembic_config(connection: Optional[Connection] = None) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_INI.parent / "migrations"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def _run(bind: Union[Engine, Connection], fn, revision: str) -> None:
    if isinstance(bind, Engine):
        with bind.begin() as conn:
            fn(alembic_config(conn), revision)
    else:
        fn(alembic_config(bind), revision)


def upgrade(bind: Union[Engine, Connection], revision: str = "head") -> None:
    _run(bind, command.upgrade, revision)


def downgrade(bind: Union[Engine, Connection], revision: str) -> None:
    _run(bind, command.downgrade, revision)


def head_revision() -> Optional[str]:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(bind: Union[Engine, Connection]) -> Optional[str]:
    if isinstance(bind, Engine):
        with bind.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    return MigrationContext.configure(bind).get_current_revision()


def ensure_schema(engine: Engine, auto: Optional[bool] = None) -> Optional[str]:
    """Make sure the database is at the latest migration before the app uses it.

    With DB_AUTO_MIGRATE=true (the default) the app migrates on start, under a Postgres advisory lock so
    several workers starting together do not race. With DB_AUTO_MIGRATE=false an outdated database is an
    error, for deployments that run `alembic upgrade head` as a separate release step.
    """
    if auto is None:
        auto = os.getenv("DB_AUTO_MIGRATE", "true").strip().lower() in {"1", "true", "yes", "on"}
    head = head_revision()
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": MIGRATION_LOCK})
        current = MigrationContext.configure(conn).get_current_revision()
        if current != head:
            if not auto:
                raise RuntimeError(f"Database schema is at {current or 'empty'}, the code needs {head}. "
                                   "Run: alembic -c backend/alembic.ini upgrade head")
            command.upgrade(alembic_config(conn), "head")
    return head


@contextmanager
def throwaway_schema(prefix: str = "tmp") -> Iterator[Engine]:
    """A migrated schema that exists only inside the `with` block (smoke tests, experiments)."""
    from app.db import make_engine
    name = f"{prefix}_{uuid.uuid4().hex[:16]}"
    admin = make_engine()
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{name}"'))
    engine = make_engine(schema=name)
    try:
        upgrade(engine)
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{name}" CASCADE'))
        admin.dispose()
