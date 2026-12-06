from __future__ import annotations

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect, text

from app.db import database_url, make_engine
from app.db.migrate import current_revision, downgrade, ensure_schema, head_revision, upgrade
from app.db.schema import metadata


def test_start_up_check_migrates_or_refuses_an_outdated_database(pg_schema):
    engine = make_engine(schema=pg_schema)
    try:
        with pytest.raises(RuntimeError, match="alembic -c backend/alembic.ini upgrade head"):
            ensure_schema(engine, auto=False)
        assert current_revision(engine) is None  # refusing does not touch the database
        assert ensure_schema(engine, auto=True) == head_revision() == current_revision(engine)
        assert ensure_schema(engine, auto=False) == head_revision()  # up to date: nothing to do
    finally:
        engine.dispose()


def test_database_url_is_normalised_to_psycopg():
    assert database_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert database_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert database_url("postgresql+psycopg://u:p@h/db") == "postgresql+psycopg://u:p@h/db"


@pytest.mark.parametrize("url", ["sqlite:///var/app.db", "mysql://u:p@h/db", "mongodb://h/db"])
def test_other_databases_are_refused(url):
    with pytest.raises(ValueError, match="PostgreSQL"):
        database_url(url)


def test_schema_names_are_validated():
    with pytest.raises(ValueError, match="invalid schema"):
        make_engine(schema='x"; DROP TABLE users; --')


def test_migrations_reach_head_inside_the_test_schema(db_engine, pg_schema):
    assert current_revision(db_engine) == head_revision()
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT current_schema()")).scalar() == pg_schema
    assert "alembic_version" in inspect(db_engine).get_table_names(schema=pg_schema)


def test_migrations_match_the_table_declarations(db_engine):
    """A table or column declared in app.db.schema without a migration (or the reverse) fails here."""
    with db_engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), metadata)
    assert diff == []


def test_every_migration_downgrades_and_upgrades_again(pg_schema):
    engine = make_engine(schema=pg_schema)
    try:
        upgrade(engine)
        downgrade(engine, "base")
        assert current_revision(engine) is None
        upgrade(engine)
        assert current_revision(engine) == head_revision()
    finally:
        engine.dispose()
