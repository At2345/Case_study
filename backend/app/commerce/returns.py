"""Returns: register, grade, decide what happens to the goods, optionally put them back on sale.

Dispositions follow the EU waste hierarchy; destruction is not offered (ESPR, Regulation (EU) 2024/1781,
bans destroying unsold apparel and footwear for large firms from 19 July 2026 and requires disclosure
of discarded unsold goods). Grade decides the suggestion; the user may pick any allowed disposition.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.commerce.erp import SKU
from app.commerce.store import CommerceStore, new_id, now_iso

REASONS = ("damaged", "defective", "wrong_item", "not_as_described", "too_small", "too_large", "changed_mind", "late", "other")
GRADES = {"A": "as new", "B": "good, opened", "C": "used or cosmetic damage", "D": "defective"}
DISPOSITIONS = ("restock", "outlet", "refurbish", "return_to_supplier", "donate", "recycle")
SUGGESTED = {"A": "restock", "B": "outlet", "C": "refurbish", "D": "return_to_supplier"}


class ReturnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str = Field(pattern=SKU)
    quantity: int = Field(1, ge=1, le=10_000)
    reason: str = Field("other", pattern="^(" + "|".join(REASONS) + ")$")
    order_key: Optional[str] = Field(None, max_length=120)
    connection_id: Optional[str] = Field(None, max_length=32)
    refund_amount: Optional[float] = Field(None, ge=0)
    customer_key: Optional[str] = Field(None, max_length=200)
    note: Optional[str] = Field(None, max_length=1000)


class Returns:
    def __init__(self, store: CommerceStore, hub: Any) -> None:
        self.store, self.hub = store, hub
        self.inventory: Any = None  # set by Commerce: restocked units go back into a warehouse

    def _event(self, r: Dict[str, Any], event: str, user: str, detail: Any = None) -> None:
        r.setdefault("timeline", []).append({"at": now_iso(), "event": event, "by": user, "detail": detail})

    def register(self, tenant: str, data: Dict[str, Any], user: str, status: str = "received") -> Dict[str, Any]:
        r = ReturnIn.model_validate(data).model_dump()
        if r["order_key"] and not r["connection_id"]:
            r["connection_id"] = r["order_key"].split(":", 1)[0]
        rid = new_id()
        r.update(id=rid, status=status, grade=None, disposition=None)
        self._event(r, status, user, r["reason"])
        return self.store.put(tenant, "return", rid, r)

    def receive(self, tenant: str, rid: str, user: str) -> Dict[str, Any]:
        """A requested (portal) return arrived at the warehouse."""
        with self.store.lock:
            r = self.store.get(tenant, "return", rid)
            if r["status"] != "requested":
                raise ValueError(f"only requested returns can be marked received (this one is {r['status']})")
            r["status"] = "received"
            self._event(r, "received", user, r.get("rma"))
            return self.store.put(tenant, "return", rid, r)

    def list(self, tenant: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.store.list(tenant, "return", (lambda d: d["status"] == status) if status else None)

    def grade(self, tenant: str, rid: str, grade: str, user: str) -> Dict[str, Any]:
        if grade not in GRADES:
            raise ValueError(f"grade must be one of {list(GRADES)}")
        with self.store.lock:
            r = self.store.get(tenant, "return", rid)
            if r["status"] == "closed":
                raise ValueError("return is already closed")
            if r["status"] == "requested":
                raise ValueError("the parcel has not arrived yet; mark it received first")
            suggestion = SUGGESTED[grade]
            if grade == "D" and not (self.store.find(tenant, "item", r["sku"]) or {}).get("supplier_id"):
                suggestion = "recycle"
            r.update(grade=grade, suggested_disposition=suggestion, status="graded")
            self._event(r, "graded", user, f"{grade} ({GRADES[grade]})")
            return self.store.put(tenant, "return", rid, r)

    def close(self, tenant: str, rid: str, user: str, disposition: Optional[str] = None,
              restock_connection: Optional[str] = None, restock_warehouse: Optional[str] = None) -> Dict[str, Any]:
        with self.store.lock:
            r = self.store.get(tenant, "return", rid)
            if r["status"] != "graded":
                raise ValueError("grade the return before closing it")
            disposition = disposition or r["suggested_disposition"]
            if disposition not in DISPOSITIONS:
                raise ValueError(f"disposition must be one of {list(DISPOSITIONS)}; destruction is not offered")
            if restock_connection and disposition != "restock":
                raise ValueError("only restocked goods go back to a channel")
            if restock_connection:
                if self.hub is None:
                    raise ValueError("no channel hub")
                rows = self.hub.store.inventory(tenant, restock_connection, r["sku"])
                current = rows[0]["quantity"] if rows else 0
                self.hub.set_inventory(tenant, restock_connection, r["sku"], int(current + r["quantity"]))
                r["restocked_to"] = restock_connection
            if disposition == "restock" and self.inventory is not None and (restock_warehouse or self.inventory.has_ledger(tenant)):
                r["restocked_into"] = self.inventory.on_returned(tenant, r, restock_warehouse, user)
            r.update(disposition=disposition, status="closed", closed_at=now_iso())
            self._event(r, "closed", user, disposition)
            return self.store.put(tenant, "return", rid, r)

    def summary(self, tenant: str, days: int = 90) -> Dict[str, Any]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        rows = [r for r in self.store.list(tenant, "return") if r.get("created_at", "") >= since]
        sold: Dict[str, float] = defaultdict(float)
        if self.hub is not None:
            for o in self.hub.store.orders_between(tenant, since=since):
                for line in o["lines"]:
                    if line.get("sku"):
                        sold[line["sku"]] += float(line.get("quantity") or 0)
        returned: Dict[str, int] = defaultdict(int)
        for r in rows:
            returned[r["sku"]] += r["quantity"]
        by_sku = [{"sku": s, "returned": q, "sold": sold.get(s, 0),
                   "return_rate": round(q / sold[s], 3) if sold.get(s) else None,
                   "top_reason": Counter(r["reason"] for r in rows if r["sku"] == s).most_common(1)[0][0]}
                  for s, q in returned.items()]
        by_sku.sort(key=lambda x: -(x["return_rate"] or 0))
        return {"days": days, "count": len(rows), "reasons": dict(Counter(r["reason"] for r in rows)),
                "dispositions": dict(Counter(r["disposition"] for r in rows if r.get("disposition"))), "skus": by_sku}
