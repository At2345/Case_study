"""Operational database: PostgreSQL through SQLAlchemy Core.

`DATABASE_URL` selects the server (default: the local `docker compose up -d db` container). Only PostgreSQL
is supported; `postgres://` and `postgresql://` URLs are rewritten to the psycopg 3 driver.
Tables are declared in `app.db.schema` and created by Alembic migrations (`backend/migrations`).
"""
from __future__ import annotations

import os
import re
from typing import Any, Optional

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

DEFAULT_URL = "postgresql+psycopg://sop:sop@localhost:5432/sop"
_SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def database_url(url: Optional[str] = None) -> str:
    """The configured URL, normalised to the psycopg 3 driver. Anything but PostgreSQL is refused."""
    raw = (url or os.getenv("DATABASE_URL") or DEFAULT_URL).strip()
    for prefix in ("postgres://", "postgresql://"):
        if raw.startswith(prefix):
            raw = "postgresql+psycopg://" + raw[len(prefix):]
    if not raw.startswith("postgresql+psycopg://"):
        raise ValueError("DATABASE_URL must point to PostgreSQL (postgresql://...); other databases are not supported.")
    return raw


def make_engine(url: Optional[str] = None, *, schema: Optional[str] = None, **kwargs: Any) -> Engine:
    """An engine for the configured database. `schema` pins the search path (tests use one schema each)."""
    connect_args = dict(kwargs.pop("connect_args", {}) or {})
    if schema is not None:
        if not _SCHEMA_NAME.match(schema):
            raise ValueError(f"invalid schema name {schema!r}")
        connect_args["options"] = f"-csearch_path={schema}"
    return create_engine(database_url(url), pool_pre_ping=True, connect_args=connect_args, **kwargs)
