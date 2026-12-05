"""Shared fixtures. Database tests run against PostgreSQL (DATABASE_URL, default: the local compose
container) and each test gets its own schema, created by the real migrations and dropped afterwards."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.db import database_url, make_engine
from app.db.migrate import upgrade


@pytest.fixture(scope="session")
def pg_admin():
    engine = make_engine()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except OperationalError as exc:  # Postgres is required: fail loudly instead of skipping
        engine.dispose()
        pytest.fail(f"PostgreSQL is not reachable at {database_url()!r}. Start it with "
                    f"`docker compose up -d db` or set DATABASE_URL. ({exc.orig})", pytrace=False)
    yield engine
    engine.dispose()


@pytest.fixture
def pg_schema(pg_admin):
    """A fresh, empty schema name; dropped with everything in it after the test."""
    name = "t_" + uuid.uuid4().hex[:16]
    with pg_admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{name}"'))
    yield name
    with pg_admin.begin() as conn:
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{name}" CASCADE'))


@pytest.fixture
def db_engine(pg_schema):
    """An engine whose search path is a fresh schema migrated to head."""
    engine = make_engine(schema=pg_schema)
    upgrade(engine)
    yield engine
    engine.dispose()
