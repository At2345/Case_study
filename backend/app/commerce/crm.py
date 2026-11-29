"""CRM-lite: one customer view across channels, built from channel orders (no separate customer import).

Identity is the e-mail when the channel provides it, otherwise the channel's customer id scoped to the
connection. Only id, name and e-mail are kept (data minimisation); Amazon buyer data is never stored.
`erase` removes a customer's identity everywhere for GDPR erasure requests.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

from app.commerce.store import CommerceStore


def customer_key(customer: Optional[Dict[str, Any]], connection_id: str) -> Optional[str]:
    if not customer:
        return None
    if customer.get("email"):
        return str(customer["email"]).strip().lower()
    if customer.get("id"):
        return f"{connection_id}:{customer['id']}"
    return None


def mask_email(email: Optional[str]) -> Optional[str]:
    if not email or "@" not in email:
        return email
    name, domain = email.split("@", 1)
    return f"{name[:1]}***@{domain}"


class Crm:
    def __init__(self, store: CommerceStore, hub: Any) -> None:
        self.store, self.hub = store, hub

    def _orders(self, tenant: str) -> List[Dict[str, Any]]:
        return self.hub.store.orders_between(tenant) if self.hub is not None else []

    def customers(self, tenant: str, q: Optional[str] = None, limit: int = 500) -> List[Dict[str, Any]]:
        agg: Dict[str, Dict[str, Any]] = {}
        for o in self._orders(tenant):
            key = customer_key(o.get("customer"), o["connection_id"])
            if key is None:
                continue
            c = agg.setdefault(key, {"key": key, "name": None, "email": None, "orders": 0, "revenue": defaultdict(float),
                                     "channels": set(), "countries": set(), "first_order_at": None, "last_order_at": None})
            cust = o["customer"]
            c["name"] = c["name"] or cust.get("name")
            c["email"] = c["email"] or cust.get("email")
            c["orders"] += 1
            c["revenue"][o.get("currency") or "?"] += float(o.get("total") or 0)
            c["channels"].add(o["connection_id"])
            if o.get("country"):
                c["countries"].add(o["country"])
            at = o.get("created_at")
            if at:
                c["first_order_at"] = min(filter(None, [c["first_order_at"], at]))
                c["last_order_at"] = max(filter(None, [c["last_order_at"], at]))
        q = (q or "").lower()
        rows = [{**c, "revenue": {k: round(v, 2) for k, v in c["revenue"].items()}, "channels": sorted(c["channels"]),
                 "countries": sorted(c["countries"])} for c in agg.values()
                if not q or q in c["key"] or q in (c["name"] or "").lower()]
        rows.sort(key=lambda c: c["last_order_at"] or "", reverse=True)
        return rows[:limit]

    def customer(self, tenant: str, key: str) -> Dict[str, Any]:
        match = next((c for c in self.customers(tenant) if c["key"] == key), None)
        if match is None:
            raise KeyError(f"customer {key} not found")
        orders = [o for o in self._orders(tenant) if customer_key(o.get("customer"), o["connection_id"]) == key]
        cases = self.store.list(tenant, "case", lambda d: d.get("customer_key") == key)
        return {**match, "orders_list": sorted(orders, key=lambda o: o.get("created_at") or "", reverse=True), "cases": cases}

    def erase(self, tenant: str, key: str) -> Dict[str, Any]:
        erased = self.hub.store.erase_customer(tenant, lambda c, cid: customer_key(c, cid) == key) if self.hub else 0
        cases = 0
        for case in self.store.list(tenant, "case", lambda d: d.get("customer_key") == key):
            case.update(customer_key=None, customer_name="(erased)", customer_email=None)
            for m in case.get("messages", []):
                if m.get("direction") == "in":
                    m["text"] = "(erased)"
            self.store.put(tenant, "case", case["id"], case)
            cases += 1
        for r in self.store.list(tenant, "return", lambda d: d.get("customer_key") == key):
            r["customer_key"] = None
            self.store.put(tenant, "return", r["id"], r)
        profile = self.store.delete(tenant, "customer", key)
        if erased == 0 and cases == 0 and not profile:
            raise KeyError(f"customer {key} not found")
        return {"orders_anonymised": erased, "cases_anonymised": cases}
