"""Table declarations (SQLAlchemy Core). Every change here needs an Alembic migration;
`tests/test_db.py` fails when the migrations and these declarations disagree."""
from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    MetaData,
    PrimaryKeyConstraint,
    Table,
    Text,
    func,
)

# Stable constraint names, so migrations can refer to (and drop) them on every database.
NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata = MetaData(naming_convention=NAMING)


def _created_at() -> Column:
    return Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now())


def _tenant_fk() -> Column:
    return Column("tenant_id", Text, ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)


# ---------------------------------------------------------------- core (migration 0002)
tenants = Table(
    "tenants", metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    _created_at(),
    CheckConstraint("id ~ '^[a-z0-9][a-z0-9_-]{0,63}$'", name="id_format"),
)

users = Table(
    "users", metadata,
    Column("username", Text, primary_key=True),
    _tenant_fk(),
    Column("role", Text, nullable=False),
    Column("password_hash", Text, nullable=False),
    _created_at(),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("role IN ('planner', 'admin', 'auditor')", name="role"),
)

api_keys = Table(
    "api_keys", metadata,
    Column("id", Text, primary_key=True),
    _tenant_fk(),
    Column("name", Text, nullable=False),
    Column("role", Text, nullable=False),
    Column("secret_hash", Text, nullable=False),
    Column("created_by", Text, nullable=False),
    _created_at(),
    Column("last_used_at", DateTime(timezone=True)),
    Column("revoked_at", DateTime(timezone=True)),
    CheckConstraint("role IN ('planner', 'auditor')", name="role"),
)

hub_disabled_products = Table(
    "hub_disabled_products", metadata,
    _tenant_fk(),
    Column("product_id", Text, nullable=False),
    _created_at(),
    PrimaryKeyConstraint("tenant_id", "product_id"),
)
