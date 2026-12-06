"""Tenant rows. A tenant is created the first time anything is stored for it (user, key, switch)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection, Engine

from app.bi.tenancy import normalise
from app.db.schema import tenants


def ensure_tenant(conn: Connection, tenant_id: str, name: Optional[str] = None) -> str:
    """Create the tenant if it does not exist yet (inside the caller's transaction)."""
    tenant_id = normalise(tenant_id)
    conn.execute(insert(tenants).values(id=tenant_id, name=name or tenant_id).on_conflict_do_nothing())
    return tenant_id


def list_tenants(engine: Engine) -> List[Dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(select(tenants).order_by(tenants.c.id)).mappings().all()
    return [{**r, "created_at": r["created_at"].isoformat()} for r in rows]
