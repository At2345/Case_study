"""Inventory: a stock ledger per warehouse, the single source of truth for stock.

Every change is a movement (opening, receipt, sale, return, adjustment, transfer_in/out); on hand is the sum
of movements per SKU and warehouse. Reserved = units on orders that are routed to the warehouse but not
shipped yet, plus unrouted new orders (reserved against the company total). Available = on hand - reserved.
Kits (bundles) have no stock of their own: selling one consumes its components, and its availability is
what the components allow. "Publish" writes available stock to every writable channel that lists the SKU.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.commerce.store import CommerceStore, new_id, now_iso

MOVE_TYPES = ("opening", "receipt", "sale", "return", "adjustment", "transfer_in", "transfer_out")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS stock_moves (
    tenant TEXT NOT NULL, id TEXT NOT NULL, at TEXT NOT NULL, sku TEXT NOT NULL, warehouse_id TEXT NOT NULL,
    quantity REAL NOT NULL, type TEXT NOT NULL, ref TEXT, by TEXT, note TEXT, unit_cost REAL,
    PRIMARY KEY (tenant, id)
);
CREATE INDEX IF NOT EXISTS idx_moves_sku ON stock_moves (tenant, sku, warehouse_id);
CREATE INDEX IF NOT EXISTS idx_moves_at ON stock_moves (tenant, at);
"""


class Inventory:
    def __init__(self, store: CommerceStore, hub: Any, orders: Any) -> None:
        self.store, self.hub, self.orders = store, hub, orders
        with closing(self._connect()) as con:
            con.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.store.path, timeout=30, isolation_level=None)
        con.row_factory = sqlite3.Row
        return con

    # ------------------------------------------------------------------ helpers
    def _warehouse(self, tenant: str, wid: str) -> Dict[str, Any]:
        return self.store.get(tenant, "warehouse", wid)  # KeyError -> 404

    def default_warehouse(self, tenant: str) -> Optional[str]:
        routing = self.store.find(tenant, "setting", "routing") or {}
        if routing.get("default_warehouse_id") and self.store.find(tenant, "warehouse", routing["default_warehouse_id"]):
            return routing["default_warehouse_id"]
        own = sorted((w for w in self.store.list(tenant, "warehouse") if w.get("kind") == "own"), key=lambda w: w["created_at"])
        return own[0]["id"] if own else None

    def components(self, tenant: str, sku: str) -> List[Tuple[str, float]]:
        """[(component sku, quantity per kit)] for kits; [(sku, 1)] for normal items."""
        item = self.store.find(tenant, "item", sku) or {}
        comps = item.get("components") or []
        return [(c["sku"], float(c["quantity"])) for c in comps] or [(sku, 1.0)]

    def has_ledger(self, tenant: str) -> bool:
        with closing(self._connect()) as con:
            return con.execute("SELECT 1 FROM stock_moves WHERE tenant=? LIMIT 1", (tenant,)).fetchone() is not None

    # ------------------------------------------------------------------ movements
    def move(self, tenant: str, sku: str, warehouse_id: str, quantity: float, type_: str, by: str,
             ref: Optional[str] = None, note: Optional[str] = None, at: Optional[str] = None) -> Dict[str, Any]:
        return self.moves_bulk(tenant, [(sku, warehouse_id, quantity, type_, ref, note)], by, at)[0]

    def moves_bulk(self, tenant: str, rows: Iterable[Tuple[str, str, float, str, Optional[str], Optional[str]]], by: str,
                   at: Optional[str] = None) -> List[Dict[str, Any]]:
        out = []
        costs = {i["sku"]: i.get("cost") for i in self.store.list(tenant, "item")}
        with self.store.lock, closing(self._connect()) as con:
            con.execute("BEGIN")
            for sku, wid, qty, type_, ref, note in rows:
                if type_ not in MOVE_TYPES:
                    raise ValueError(f"movement type must be one of {list(MOVE_TYPES)}")
                if not qty:
                    continue
                m = {"id": new_id(), "at": at or now_iso(), "sku": sku, "warehouse_id": wid, "quantity": float(qty),
                     "type": type_, "ref": ref, "by": by, "note": note, "unit_cost": costs.get(sku)}
                con.execute("INSERT INTO stock_moves (tenant, id, at, sku, warehouse_id, quantity, type, ref, by, note, unit_cost) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (tenant, m["id"], m["at"], sku, wid, m["quantity"], type_, ref, by,
                                                               note, m["unit_cost"]))
                out.append(m)
            con.execute("COMMIT")
        return out

    def movements(self, tenant: str, sku: Optional[str] = None, warehouse_id: Optional[str] = None,
                  type_: Optional[str] = None, limit: int = 500) -> List[Dict[str, Any]]:
        sql, args = "SELECT * FROM stock_moves WHERE tenant=?", [tenant]
        for col, val in (("sku", sku), ("warehouse_id", warehouse_id), ("type", type_)):
            if val:
                sql, args = sql + f" AND {col}=?", args + [val]
        with closing(self._connect()) as con:
            rows = con.execute(sql + " ORDER BY at DESC, rowid DESC LIMIT ?", args + [limit]).fetchall()
        return [{k: r[k] for k in r.keys() if k != "tenant"} for r in rows]

    def purge(self, tenant: str, refs_prefixes: Iterable[str] = (), warehouse_ids: Iterable[str] = ()) -> int:
        n = 0
        with self.store.lock, closing(self._connect()) as con:
            for wid in warehouse_ids:
                n += con.execute("DELETE FROM stock_moves WHERE tenant=? AND warehouse_id=?", (tenant, wid)).rowcount
            for p in refs_prefixes:
                n += con.execute("DELETE FROM stock_moves WHERE tenant=? AND substr(ref,1,?)=?", (tenant, len(p), p)).rowcount
        return n

    # ------------------------------------------------------------------ levels
    def on_hand(self, tenant: str) -> Dict[Tuple[str, str], float]:
        with closing(self._connect()) as con:
            rows = con.execute("SELECT sku, warehouse_id, SUM(quantity) q FROM stock_moves WHERE tenant=? GROUP BY sku, warehouse_id",
                               (tenant,)).fetchall()
        return {(r["sku"], r["warehouse_id"]): float(r["q"]) for r in rows}

    def reserved(self, tenant: str) -> Dict[Tuple[str, Optional[str]], float]:
        """Units on open orders: routed ones against their warehouse, new ones against None (company-wide)."""
        out: Dict[Tuple[str, Optional[str]], float] = defaultdict(float)
        for o in self.orders.inbox(tenant, days=90):
            if o["status"] not in ("new", "routed", "on_hold"):
                continue
            wid = o.get("warehouse_id") if o["status"] == "routed" else None
            for line in o["lines"]:
                if not line.get("sku"):
                    continue
                for comp, per in self.components(tenant, line["sku"]):
                    out[(comp, wid)] += float(line.get("quantity") or 0) * per
        return out

    def levels(self, tenant: str, warehouse_id: Optional[str] = None) -> Dict[str, Any]:
        hand, res = self.on_hand(tenant), self.reserved(tenant)
        items = {i["sku"]: i for i in self.store.list(tenant, "item")}
        names = {w["id"]: w["name"] for w in self.store.list(tenant, "warehouse")}
        rows = []
        for (sku, wid), q in sorted(hand.items()):
            if warehouse_id and wid != warehouse_id:
                continue
            reserved = res.get((sku, wid), 0.0)
            cost = (items.get(sku) or {}).get("cost")
            rows.append({"sku": sku, "name": (items.get(sku) or {}).get("name"), "warehouse_id": wid, "warehouse": names.get(wid, wid),
                         "on_hand": round(q, 3), "reserved": round(reserved, 3), "available": round(q - reserved, 3),
                         "value": round(q * cost, 2) if cost is not None and q > 0 else None,
                         "bin": (items.get(sku) or {}).get("attributes", {}).get("bin")})
        avail = self.available(tenant, hand, res)
        kits = [{"sku": s, "name": i["name"], "available": avail.get(s, 0),
                 "components": i["components"]} for s, i in items.items() if i.get("components")]
        return {"rows": rows, "kits": kits, "warehouses": names,
                "totals": {"on_hand": round(sum(r["on_hand"] for r in rows), 2), "value": round(sum(r["value"] or 0 for r in rows), 2),
                           "negative": sum(1 for r in rows if r["on_hand"] < 0), "out_of_stock": sum(1 for s, a in avail.items()
                                                                                              if a <= 0 and s in items)}}

    def available(self, tenant: str, hand: Optional[Dict] = None, res: Optional[Dict] = None) -> Dict[str, float]:
        """Company-wide available units per SKU (kits from their components)."""
        hand = self.on_hand(tenant) if hand is None else hand
        res = self.reserved(tenant) if res is None else res
        per: Dict[str, float] = defaultdict(float)
        for (sku, _), q in hand.items():
            per[sku] += q
        for (sku, _), q in res.items():
            per[sku] -= q
        out = {s: max(round(q, 3), 0.0) for s, q in per.items()}
        for item in self.store.list(tenant, "item"):
            comps = item.get("components") or []
            if comps:
                out[item["sku"]] = float(min(int(out.get(c["sku"], 0) // float(c["quantity"])) for c in comps))
        return out

    # ------------------------------------------------------------------ operations
    def adjust(self, tenant: str, sku: str, warehouse_id: str, quantity: float, by: str, note: Optional[str] = None) -> Dict[str, Any]:
        self._warehouse(tenant, warehouse_id)
        self.store.get(tenant, "item", sku)
        if self.store.get(tenant, "item", sku).get("components"):
            raise ValueError("kits have no stock of their own; adjust their components")
        return self.move(tenant, sku, warehouse_id, quantity, "adjustment", by, note=note or "manual adjustment")

    def count(self, tenant: str, warehouse_id: str, counts: List[Dict[str, Any]], by: str) -> Dict[str, Any]:
        """Stock count: book the difference between counted and on-hand as adjustments."""
        self._warehouse(tenant, warehouse_id)
        hand = self.on_hand(tenant)
        cid = new_id()
        lines, rows = [], []
        for c in counts:
            sku, counted = str(c["sku"]), float(c["counted"])
            if counted < 0:
                raise ValueError("counted quantities cannot be negative")
            self.store.get(tenant, "item", sku)
            diff = round(counted - hand.get((sku, warehouse_id), 0.0), 3)
            lines.append({"sku": sku, "counted": counted, "difference": diff})
            if diff:
                rows.append((sku, warehouse_id, diff, "adjustment", f"count:{cid}", "stock count"))
        self.moves_bulk(tenant, rows, by)
        doc = {"warehouse_id": warehouse_id, "lines": lines, "by": by, "differences": sum(1 for x in lines if x["difference"])}
        return self.store.put(tenant, "stock_count", cid, doc)

    def transfer(self, tenant: str, sku: str, from_wh: str, to_wh: str, quantity: float, by: str) -> List[Dict[str, Any]]:
        if from_wh == to_wh:
            raise ValueError("choose two different warehouses")
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        self._warehouse(tenant, from_wh)
        self._warehouse(tenant, to_wh)
        have = self.on_hand(tenant).get((sku, from_wh), 0.0)
        if have < quantity:
            raise ValueError(f"only {have:g} of {sku} on hand in that warehouse")
        ref = f"transfer:{new_id()}"
        return self.moves_bulk(tenant, [(sku, from_wh, -quantity, "transfer_out", ref, None),
                                        (sku, to_wh, quantity, "transfer_in", ref, None)], by)

    def opening_from_channels(self, tenant: str, warehouse_id: str, by: str) -> Dict[str, Any]:
        """Take the channels' current stock (highest figure per SKU) as opening balance for SKUs without movements."""
        self._warehouse(tenant, warehouse_id)
        known = {sku for sku, _ in self.on_hand(tenant)}
        per: Dict[str, float] = defaultdict(float)
        for r in self.hub.store.inventory(tenant):
            per[r["sku"]] = max(per[r["sku"]], float(r["quantity"]))
        kits = {i["sku"] for i in self.store.list(tenant, "item") if i.get("components")}
        rows = [(sku, warehouse_id, q, "opening", "opening:channels", "opening balance from channel stock")
                for sku, q in sorted(per.items()) if sku not in known and sku not in kits and q > 0]
        self.moves_bulk(tenant, rows, by)
        return {"skus": len(rows), "units": sum(r[2] for r in rows)}

    def publish(self, tenant: str, by: str, connection_ids: Optional[List[str]] = None) -> Dict[str, Any]:
        """Write available stock to each writable channel for the SKUs it lists."""
        avail = self.available(tenant)
        applied, unchanged, errors = 0, 0, []
        for conn in self.hub.store.list_connections(tenant):
            ctype = self.hub.types.get(conn["type"])
            if not conn["enabled"] or not ctype or "inventory_write" not in ctype.capabilities:
                continue
            if connection_ids and conn["id"] not in connection_ids:
                continue
            for row in self.hub.store.inventory(tenant, conn["id"]):
                if row["sku"] not in avail:
                    continue
                target = int(avail[row["sku"]])
                if int(row["quantity"]) == target:
                    unchanged += 1
                    continue
                try:
                    self.hub.set_inventory(tenant, conn["id"], row["sku"], target)
                    applied += 1
                except Exception as exc:  # one channel failing must not stop the others
                    errors.append({"connection_id": conn["id"], "sku": row["sku"], "error": str(exc)[:200]})
        self.store.put(tenant, "setting", "stock_publish", {"at": now_iso(), "by": by, "applied": applied, "errors": len(errors)})
        return {"applied": applied, "unchanged": unchanged, "errors": errors}

    # ------------------------------------------------------------------ hooks from other products
    def on_shipped(self, tenant: str, key: str, shipments: List[Dict[str, Any]], by: str) -> None:
        rows = []
        for s in shipments:
            for line in s["lines"]:
                for comp, per in self.components(tenant, line["sku"]):
                    rows.append((comp, s["warehouse_id"], -float(line["quantity"]) * per, "sale", f"order:{key}", None))
        self.moves_bulk(tenant, rows, by)

    def on_received(self, tenant: str, po: Dict[str, Any], lines: List[Tuple[str, float]], warehouse_id: Optional[str], by: str) -> None:
        wid = warehouse_id or po.get("warehouse_id") or self.default_warehouse(tenant)
        if not wid:
            return  # no warehouse yet: receipts stay channel-only
        self.moves_bulk(tenant, [(sku, wid, q, "receipt", f"po:{po['number']}", None) for sku, q in lines], by)

    def on_returned(self, tenant: str, ret: Dict[str, Any], warehouse_id: Optional[str], by: str) -> Optional[str]:
        wid = warehouse_id or self.default_warehouse(tenant)
        if wid:
            self.moves_bulk(tenant, [(c, wid, ret["quantity"] * per, "return", f"return:{ret['id']}", ret.get("grade"))
                                     for c, per in self.components(tenant, ret["sku"])], by)
        return wid

    def turnover(self, tenant: str, days: int = 30) -> Dict[str, float]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        with closing(self._connect()) as con:
            rows = con.execute("SELECT sku, -SUM(quantity) q FROM stock_moves WHERE tenant=? AND type='sale' AND at>=? GROUP BY sku",
                               (tenant, since)).fetchall()
        return {r["sku"]: float(r["q"]) for r in rows}
