"""Commerce document store (SQLite) shared by the Trading Hub products.

One table of JSON documents keyed by (tenant, kind, id): items, suppliers, purchase orders, receipts,
warehouses, routing rules, fulfilments, price rules, returns, service cases. Small and dependency-free;
it suits the order of magnitude of an SME trader (thousands of SKUs, tens of thousands of orders).
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

KINDS = ("item", "supplier", "purchase_order", "receipt", "warehouse", "routing_rule", "fulfilment", "price_rule",
         "price_state", "return", "case", "setting", "stock_count", "order_rule", "promotion", "customer", "macro", "family", "competitor_price", "ad_spend")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
    tenant TEXT NOT NULL, kind TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (tenant, kind, id)
);
CREATE INDEX IF NOT EXISTS idx_docs_kind ON docs (tenant, kind, updated_at);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return uuid.uuid4().hex[:12]


class CommerceStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with closing(self._connect()) as con:
            con.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        con.row_factory = sqlite3.Row
        return con

    @staticmethod
    def _check(kind: str) -> None:
        if kind not in KINDS:
            raise ValueError(f"unknown document kind {kind}")

    def put(self, tenant: str, kind: str, doc_id: str, data: Dict[str, Any], at: Optional[str] = None) -> Dict[str, Any]:
        """Insert or replace a document. `at` backdates it (demo data and imports)."""
        self._check(kind)
        now = at or now_iso()
        with self.lock, closing(self._connect()) as con:
            old = con.execute("SELECT created_at FROM docs WHERE tenant=? AND kind=? AND id=?", (tenant, kind, doc_id)).fetchone()
            created = old["created_at"] if old and not at else now
            doc = {**data, "id": doc_id, "created_at": created, "updated_at": now}
            con.execute("INSERT INTO docs (tenant, kind, id, data, created_at, updated_at) VALUES (?,?,?,?,?,?) "
                        "ON CONFLICT (tenant, kind, id) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at",
                        (tenant, kind, doc_id, json.dumps(doc, default=str), created, now))
        return doc

    def get(self, tenant: str, kind: str, doc_id: str) -> Dict[str, Any]:
        self._check(kind)
        with closing(self._connect()) as con:
            row = con.execute("SELECT data FROM docs WHERE tenant=? AND kind=? AND id=?", (tenant, kind, doc_id)).fetchone()
        if row is None:
            raise KeyError(f"{kind.replace('_', ' ')} {doc_id} not found")
        return json.loads(row["data"])

    def find(self, tenant: str, kind: str, doc_id: str) -> Optional[Dict[str, Any]]:
        try:
            return self.get(tenant, kind, doc_id)
        except KeyError:
            return None

    def list(self, tenant: str, kind: str, where: Optional[Callable[[Dict[str, Any]], bool]] = None,
             limit: int = 100_000) -> List[Dict[str, Any]]:
        self._check(kind)
        with closing(self._connect()) as con:
            rows = con.execute("SELECT data FROM docs WHERE tenant=? AND kind=? ORDER BY updated_at DESC",
                               (tenant, kind)).fetchall()
        docs = (json.loads(r["data"]) for r in rows)
        return [d for d in docs if where is None or where(d)][:limit]

    def delete(self, tenant: str, kind: str, doc_id: str) -> bool:
        self._check(kind)
        with self.lock, closing(self._connect()) as con:
            return con.execute("DELETE FROM docs WHERE tenant=? AND kind=? AND id=?", (tenant, kind, doc_id)).rowcount > 0

    def find_any(self, kind: str, doc_id: str) -> List[Tuple[str, Dict[str, Any]]]:
        """(tenant, document) for every tenant that has this document (e.g. public portal tokens)."""
        self._check(kind)
        with closing(self._connect()) as con:
            rows = con.execute("SELECT tenant, data FROM docs WHERE kind=? AND id=?", (kind, doc_id)).fetchall()
        return [(r["tenant"], json.loads(r["data"])) for r in rows]

    def put_bulk(self, tenant: str, kind: str, rows: Iterable[Tuple[str, Dict[str, Any], str]]) -> int:
        """Write many (id, data, at) documents in one transaction (bulk loads)."""
        self._check(kind)
        n = 0
        with self.lock, closing(self._connect()) as con:
            con.execute("BEGIN")
            for doc_id, data, at in rows:
                doc = {**data, "id": doc_id, "created_at": at, "updated_at": at}
                con.execute("INSERT INTO docs (tenant, kind, id, data, created_at, updated_at) VALUES (?,?,?,?,?,?) "
                            "ON CONFLICT (tenant, kind, id) DO UPDATE SET data = excluded.data, created_at = excluded.created_at, "
                            "updated_at = excluded.updated_at", (tenant, kind, doc_id, json.dumps(doc, default=str), at, at))
                n += 1
            con.execute("COMMIT")
        return n

    def delete_where(self, tenant: str, kind: str, id_prefixes: Iterable[str]) -> int:
        """Delete documents whose id starts with one of the prefixes (e.g. everything of a removed channel)."""
        self._check(kind)
        n = 0
        with self.lock, closing(self._connect()) as con:
            for prefix in id_prefixes:
                n += con.execute("DELETE FROM docs WHERE tenant=? AND kind=? AND substr(id, 1, ?) = ?",
                                 (tenant, kind, len(prefix), prefix)).rowcount
        return n

    def delete_ids(self, tenant: str, pairs: Iterable[Tuple[str, str]]) -> int:
        n = 0
        with self.lock, closing(self._connect()) as con:
            con.execute("BEGIN")
            for kind, doc_id in pairs:
                n += con.execute("DELETE FROM docs WHERE tenant=? AND kind=? AND id=?", (tenant, kind, doc_id)).rowcount
            con.execute("COMMIT")
        return n

    def put_many(self, tenant: str, kind: str, docs: Iterable[Dict[str, Any]], key: str = "id") -> int:
        n = 0
        for d in docs:
            self.put(tenant, kind, str(d[key]), d)
            n += 1
        return n
