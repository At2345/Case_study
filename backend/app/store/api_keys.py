"""API keys for machine clients (n8n, scripts).

Key format: `sopk_<key_id>_<secret>`. Only a SHA-256 hash of the secret is stored (table `api_keys`); the full
key is shown once at creation. Keys carry a role (planner or auditor, never admin) and a tenant, and the
API restricts them to the workflow endpoints.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from app.db.schema import api_keys
from app.db.tenants import ensure_tenant

PREFIX = "sopk_"
KEY_ROLES = ("planner", "auditor")
KEY_RE = re.compile(r"^sopk_([a-f0-9]{12})_([A-Za-z0-9_\-]{20,128})$")


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def is_api_key(token: str) -> bool:
    return isinstance(token, str) and token.startswith(PREFIX)


class ApiKeyStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def create(self, name: str, role: str, tenant: str, created_by: str) -> Dict[str, Any]:
        if role not in KEY_ROLES:
            raise ValueError(f"role must be one of {list(KEY_ROLES)}")
        name = (name or "").strip()
        if not 1 <= len(name) <= 80:
            raise ValueError("name must be 1-80 characters")
        key_id, secret = secrets.token_hex(6), secrets.token_urlsafe(32)
        with self.engine.begin() as conn:
            tenant_id = ensure_tenant(conn, tenant)
            row = conn.execute(insert(api_keys).values(
                id=key_id, tenant_id=tenant_id, name=name, role=role, secret_hash=_hash(secret), created_by=created_by,
            ).returning(*api_keys.c)).mappings().one()
        return {**_public(row), "key": f"{PREFIX}{key_id}_{secret}"}

    def import_row(self, row: Dict[str, Any]) -> bool:
        """Insert a key from the old api_keys.json (hash included). Existing ids are kept."""
        values = {"id": row["id"], "name": row["name"], "role": row["role"], "secret_hash": row["hash"],
                  "created_by": row.get("created_by") or "import", "last_used_at": _ts(row.get("last_used_at")),
                  "revoked_at": _ts(row.get("revoked_at"))}
        if row.get("created_at"):
            values["created_at"] = _ts(row["created_at"])
        with self.engine.begin() as conn:
            values["tenant_id"] = ensure_tenant(conn, row["tenant"])
            inserted = conn.execute(insert(api_keys).values(**values).on_conflict_do_nothing()
                                    .returning(api_keys.c.id)).first()
        return inserted is not None

    def list(self, tenant: str) -> List[Dict[str, Any]]:
        with self.engine.connect() as conn:
            rows = conn.execute(select(api_keys).where(api_keys.c.tenant_id == tenant)
                                .order_by(api_keys.c.created_at, api_keys.c.id)).mappings().all()
        return [_public(r) for r in rows]

    def revoke(self, key_id: str, tenant: str) -> bool:
        with self.engine.begin() as conn:
            revoked = conn.execute(update(api_keys).where(
                api_keys.c.id == key_id, api_keys.c.tenant_id == tenant, api_keys.c.revoked_at.is_(None),
            ).values(revoked_at=func.now()).returning(api_keys.c.id)).first()
        return revoked is not None

    def authenticate(self, token: str) -> Optional[Dict[str, Any]]:
        m = KEY_RE.match(token or "")
        if not m:
            return None
        key_id, secret = m.groups()
        with self.engine.begin() as conn:
            row = conn.execute(select(api_keys).where(api_keys.c.id == key_id, api_keys.c.revoked_at.is_(None))
                               ).mappings().first()
            if row is None or not hmac.compare_digest(row["secret_hash"], _hash(secret)):
                return None
            row = conn.execute(update(api_keys).where(api_keys.c.id == key_id).values(last_used_at=func.now())
                               .returning(*api_keys.c)).mappings().one()
        return _public(row)


def _ts(value: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(value) if value else None


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _public(row: Mapping[str, Any]) -> Dict[str, Any]:
    """The API shape, unchanged from the JSON store: no hash, `tenant`, ISO timestamps."""
    return {"id": row["id"], "name": row["name"], "role": row["role"], "tenant": row["tenant_id"],
            "created_by": row["created_by"], "created_at": _iso(row["created_at"]),
            "last_used_at": _iso(row["last_used_at"]), "revoked_at": _iso(row["revoked_at"])}
