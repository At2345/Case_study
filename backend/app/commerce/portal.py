"""Customer return portal: customers start returns themselves with their order number and e-mail address.

The portal URL carries a random per-company token (rotate it to invalidate old links); a lookup needs both
the order number and the e-mail on the order, and reveals only that order. Policy: return window (days
after the order, or after shipping when known), non-returnable SKUs or categories, exchange allowed, and a
store-credit bonus that makes credit more attractive than a refund. Requests arrive as returns in status
"requested" with an RMA number; the warehouse marks them received, then grading continues as usual.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field

from app.commerce.returns import REASONS
from app.commerce.store import new_id

RESOLUTIONS = ("refund", "exchange", "store_credit")


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    window_days: int = Field(30, ge=1, le=365)
    non_returnable_skus: List[str] = Field(default_factory=list, max_length=1000)
    non_returnable_categories: List[str] = Field(default_factory=list, max_length=100)
    allow_exchange: bool = True
    allow_store_credit: bool = True
    store_credit_bonus_pct: float = Field(0.1, ge=0, le=1)
    instructions: str = Field("Pack the items securely and write the RMA number on the parcel.", max_length=2000)
    shop_name: Optional[str] = Field(None, max_length=80)


class RequestLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str = Field(min_length=1, max_length=80)
    quantity: int = Field(1, ge=1, le=1000)
    reason: str = Field("other", pattern="^(" + "|".join(REASONS) + ")$")


def _dt(v: str) -> datetime:
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


class ReturnPortal:
    def __init__(self, commerce: Any) -> None:
        self.c = commerce

    # ------------------------------------------------------------------ admin
    def policy(self, tenant: str) -> Dict[str, Any]:
        doc = self.c.store.find(tenant, "setting", "return_policy") or {}
        out = Policy.model_validate({k: v for k, v in doc.items() if k in Policy.model_fields}).model_dump()
        out["token"] = doc.get("token")
        return out

    def save_policy(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        current = self.policy(tenant)
        merged = Policy.model_validate({**{k: v for k, v in current.items() if k != "token"},
                                        **{k: v for k, v in data.items() if k != "token"}}).model_dump()
        merged["token"] = current.get("token") or secrets.token_urlsafe(18)
        self.c.store.put(tenant, "setting", "return_policy", merged)
        return self.policy(tenant)

    def rotate(self, tenant: str) -> Dict[str, Any]:
        doc = {**self.policy(tenant), "token": secrets.token_urlsafe(18)}
        self.c.store.put(tenant, "setting", "return_policy", doc)
        return self.policy(tenant)

    # ------------------------------------------------------------------ public
    def tenant_for(self, token: str) -> Tuple[str, Dict[str, Any]]:
        if not token or len(token) < 16:
            raise KeyError("unknown return portal")
        for tenant, doc in self.c.store.find_any("setting", "return_policy"):
            if doc.get("token") and secrets.compare_digest(doc["token"], token) and doc.get("enabled"):
                return tenant, self.policy(tenant)
        raise KeyError("unknown return portal")

    def info(self, token: str) -> Dict[str, Any]:
        _, p = self.tenant_for(token)
        return {"shop_name": p["shop_name"], "window_days": p["window_days"], "allow_exchange": p["allow_exchange"],
                "allow_store_credit": p["allow_store_credit"], "store_credit_bonus_pct": p["store_credit_bonus_pct"],
                "reasons": list(REASONS)}

    def _find_order(self, tenant: str, order_number: str, email: str) -> Dict[str, Any]:
        number, mail = order_number.strip(), email.strip().lower()
        for o in self.c.hub.store.orders_between(tenant):
            if str(o["external_id"]) == number and (o.get("customer") or {}).get("email", "").strip().lower() == mail and mail:
                return o
        raise KeyError("We could not find an order with this number and e-mail address.")

    def lookup(self, token: str, order_number: str, email: str, now: Optional[datetime] = None) -> Dict[str, Any]:
        tenant, p = self.tenant_for(token)
        o = self._find_order(tenant, order_number, email)
        now = now or datetime.now(timezone.utc)
        key = f"{o['connection_id']}:{o['external_id']}"
        f = self.c.store.find(tenant, "fulfilment", key) or {}
        start = _dt(f.get("shipped_at") or o["created_at"])
        deadline = start + timedelta(days=p["window_days"])
        items = {i["sku"]: i for i in self.c.store.list(tenant, "item")}
        already: Dict[str, int] = {}
        for r in self.c.store.list(tenant, "return", lambda d: d.get("order_key") == key):
            already[r["sku"]] = already.get(r["sku"], 0) + int(r["quantity"])
        lines = []
        for ln in o["lines"]:
            if not ln.get("sku"):
                continue
            item = items.get(ln["sku"]) or {}
            left = int(ln.get("quantity") or 0) - already.get(ln["sku"], 0)
            why = None
            if f.get("status") == "cancelled" or o.get("status") in ("Canceled", "cancelled"):
                why = "The order was cancelled."
            elif now > deadline:
                why = f"The {p['window_days']}-day return window ended on {deadline.date().isoformat()}."
            elif ln["sku"] in p["non_returnable_skus"] or (item.get("category") and item["category"] in p["non_returnable_categories"]):
                why = "This item cannot be returned."
            elif left <= 0:
                why = "A return for this item is already registered."
            lines.append({"sku": ln["sku"], "name": item.get("name") or ln["sku"], "quantity": max(left, 0),
                          "price": ln.get("price"), "returnable": why is None, "reason_not": why})
        return {"order_number": o["external_id"], "ordered_at": o["created_at"], "return_by": deadline.date().isoformat(),
                "currency": o.get("currency") or "EUR", "lines": lines}

    def request(self, token: str, order_number: str, email: str, lines: List[Dict[str, Any]], resolution: str,
                exchange_sku: Optional[str] = None, comment: Optional[str] = None) -> Dict[str, Any]:
        tenant, p = self.tenant_for(token)
        if resolution not in RESOLUTIONS:
            raise ValueError(f"resolution must be one of {list(RESOLUTIONS)}")
        if resolution == "exchange" and not p["allow_exchange"]:
            raise ValueError("Exchanges are not offered; choose a refund.")
        if resolution == "store_credit" and not p["allow_store_credit"]:
            raise ValueError("Store credit is not offered; choose a refund.")
        if resolution == "exchange" and not (exchange_sku and self.c.store.find(tenant, "item", exchange_sku)):
            raise ValueError("Choose the item you want instead.")
        wanted = [RequestLine.model_validate(ln) for ln in lines]
        if not wanted:
            raise ValueError("Choose at least one item.")
        info = self.lookup(token, order_number, email)
        allowed = {ln["sku"]: ln for ln in info["lines"]}
        o = self._find_order(tenant, order_number, email)
        key = f"{o['connection_id']}:{o['external_id']}"
        rma = f"RMA-{new_id()[:8].upper()}"
        created = []
        for w in wanted:
            line = allowed.get(w.sku)
            if not line or not line["returnable"]:
                raise ValueError(f"{w.sku}: {line['reason_not'] if line else 'not on this order'}")
            if w.quantity > line["quantity"]:
                raise ValueError(f"{w.sku}: at most {line['quantity']} can be returned")
            refund = round(float(line["price"] or 0) * w.quantity, 2)
            r = self.c.returns.register(tenant, {"sku": w.sku, "quantity": w.quantity, "reason": w.reason, "order_key": key,
                                                 "refund_amount": refund, "customer_key": email.strip().lower(),
                                                 "note": (comment or "")[:500] or None}, "portal", status="requested")
            r.update(rma=rma, resolution=resolution, exchange_sku=exchange_sku if resolution == "exchange" else None,
                     store_credit=round(refund * (1 + p["store_credit_bonus_pct"]), 2) if resolution == "store_credit" else None,
                     source="portal")
            created.append(self.c.store.put(tenant, "return", r["id"], r))
        credit = sum(r["store_credit"] or 0 for r in created)
        return {"rma": rma, "items": len(created), "resolution": resolution, "instructions": p["instructions"],
                "store_credit": round(credit, 2) if resolution == "store_credit" else None,
                "refund": round(sum(r["refund_amount"] or 0 for r in created), 2) if resolution == "refund" else None}
