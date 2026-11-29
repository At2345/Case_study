"""Pricing: rules with margin floors that include channel fees, proposals, apply to channels, consistency.

floor = landed cost x (1 + minimum margin) / (1 - channel fee)
A rule's target price is never published below the floor. Prices the hub last applied are remembered per
channel and SKU (channels do not report their own prices in the canonical data), so proposals show changes.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.channels.connectors.demo import effective_type
from app.commerce.store import CommerceStore, new_id, now_iso

DEFAULT_FEES = {"amazon": 0.15, "ebay": 0.12, "mirakl": 0.15, "shopify": 0.02, "woocommerce": 0.0}


class PriceRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Optional[str] = Field(None, max_length=32)
    name: str = Field(min_length=1, max_length=80)
    priority: int = Field(100, ge=0, le=10_000)
    sku: Optional[str] = Field(None, max_length=80)
    category: Optional[str] = Field(None, max_length=120)
    connection_ids: List[str] = Field(default_factory=list, max_length=50)
    strategy: str = Field("cost_plus", pattern="^(cost_plus|fixed|list)$")
    markup_pct: float = Field(0.5, ge=0, le=20, description="cost_plus: 0.5 = cost + 50%")
    price: Optional[float] = Field(None, gt=0, description="fixed price")
    min_margin_pct: float = Field(0.1, ge=0, le=5, description="0.1 = at least 10% over landed cost after fees")
    rounding: str = Field("99", pattern="^(none|99|95|50|whole)$")


def round_price(value: float, rounding: str) -> float:
    """Round up to the chosen ending so rounding never drops below the computed price."""
    if rounding == "none":
        return round(value, 2)
    if rounding == "whole":
        return float(math.ceil(value))
    cents = {"99": 0.99, "95": 0.95, "50": 0.50}[rounding]
    base = math.floor(value)
    candidate = base + cents
    return round(candidate if candidate >= value - 1e-9 else candidate + 1, 2)


class Pricing:
    def __init__(self, store: CommerceStore, hub: Any) -> None:
        self.store, self.hub = store, hub

    # ------------------------------------------------------------------ fees
    def fees(self, tenant: str) -> Dict[str, float]:
        """Fee share per connection: saved value, else the channel-type default."""
        saved = (self.store.find(tenant, "setting", "fees") or {}).get("fees", {})
        out = {}
        for conn in self.hub.store.list_connections(tenant):
            out[conn["id"]] = float(saved.get(conn["id"], DEFAULT_FEES.get(effective_type(conn), 0.0)))
        return out

    def save_fees(self, tenant: str, fees: Dict[str, float]) -> Dict[str, float]:
        for cid, pct in fees.items():
            self.hub.store.get_connection(tenant, cid)
            if not 0 <= float(pct) < 0.9:
                raise ValueError("fees must be between 0 and 0.9 (e.g. 0.15 = 15%)")
        current = (self.store.find(tenant, "setting", "fees") or {}).get("fees", {})
        self.store.put(tenant, "setting", "fees", {"fees": {**current, **{k: float(v) for k, v in fees.items()}}})
        return self.fees(tenant)

    # ------------------------------------------------------------------ rules
    def save_rule(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        rule = PriceRule.model_validate(data)
        if rule.strategy == "fixed" and rule.price is None:
            raise ValueError("a fixed-price rule needs a price")
        rid = rule.id or new_id()
        return self.store.put(tenant, "price_rule", rid, {**rule.model_dump(), "id": rid})

    def rules(self, tenant: str) -> List[Dict[str, Any]]:
        return sorted(self.store.list(tenant, "price_rule"), key=lambda r: (r["priority"], r["name"]))

    def _match(self, rules: List[Dict[str, Any]], item: Dict[str, Any], cid: str) -> Optional[Dict[str, Any]]:
        for r in rules:
            if r["sku"] and r["sku"] != item["sku"]:
                continue
            if r["category"] and r["category"] != item.get("category"):
                continue
            if r["connection_ids"] and cid not in r["connection_ids"]:
                continue
            return r
        return None

    # ------------------------------------------------------------------ proposals
    def proposals(self, tenant: str) -> List[Dict[str, Any]]:
        rules, fees = self.rules(tenant), self.fees(tenant)
        items = {i["sku"]: i for i in self.store.list(tenant, "item")}
        writable = {c["id"]: c for c in self.hub.store.list_connections(tenant)
                    if c["enabled"] and "price_write" in self.hub.types[c["type"]].capabilities}
        state = {s["id"]: s for s in self.store.list(tenant, "price_state")}
        out = []
        for row in self.hub.store.inventory(tenant):  # a SKU is "listed" on a channel when the channel reports stock
            cid, sku = row["connection_id"], row["sku"]
            item, conn = items.get(sku), writable.get(cid)
            if item is None or conn is None:
                continue
            rule = self._match(rules, item, cid)
            if rule is None:
                continue
            fee = fees.get(cid, 0.0)
            cost = item.get("cost")
            reason = None
            if rule["strategy"] == "fixed":
                target = float(rule["price"])
            elif rule["strategy"] == "list":
                target = item.get("price")
                if target is None:
                    reason = "item has no list price"
            else:
                target = cost * (1 + rule["markup_pct"]) / (1 - fee) if cost is not None else None
                if cost is None:
                    reason = "item has no landed cost"
            if target is None:
                out.append({"connection_id": cid, "channel": conn["name"], "sku": sku, "rule": rule["name"],
                            "status": "skipped", "reason": reason})
                continue
            floor = cost * (1 + rule["min_margin_pct"]) / (1 - fee) if cost is not None else None
            raised = floor is not None and target < floor
            price = round_price(max(target, floor or 0), rule["rounding"])
            last = (state.get(f"{cid}:{sku}") or {}).get("price")
            out.append({"connection_id": cid, "channel": conn["name"], "sku": sku, "rule": rule["name"], "fee_pct": fee,
                        "cost": cost, "floor": round(floor, 2) if floor is not None else None, "price": price,
                        "current": last, "raised_to_floor": raised,
                        "status": "unchanged" if last is not None and abs(last - price) < 0.005 else "change",
                        "currency": item.get("currency", "EUR")})
        return sorted(out, key=lambda p: (p["sku"], p["channel"]))

    def apply(self, tenant: str, user: str, keys: Optional[List[str]] = None) -> Dict[str, Any]:
        """Publish proposals with status "change" (optionally only the given connection:sku keys)."""
        applied, errors = [], []
        for p in self.proposals(tenant):
            key = f"{p['connection_id']}:{p['sku']}"
            if p["status"] != "change" or (keys is not None and key not in keys):
                continue
            try:
                self.hub.set_price(tenant, p["connection_id"], p["sku"], p["price"], p.get("currency"))
                self.store.put(tenant, "price_state", key, {"connection_id": p["connection_id"], "sku": p["sku"],
                                                            "price": p["price"], "previous": p["current"], "by": user,
                                                            "rule": p["rule"], "at": now_iso()})
                applied.append(key)
            except Exception as exc:  # one channel failing must not stop the others
                errors.append({"key": key, "error": str(exc)})
        return {"applied": applied, "errors": errors}

    def consistency(self, tenant: str, threshold: float = 0.10) -> List[Dict[str, Any]]:
        """Published prices per SKU across channels; flags spreads above the threshold."""
        by_sku: Dict[str, Dict[str, float]] = {}
        for s in self.store.list(tenant, "price_state"):
            by_sku.setdefault(s["sku"], {})[s["connection_id"]] = s["price"]
        rows = []
        for sku, prices in sorted(by_sku.items()):
            lo, hi = min(prices.values()), max(prices.values())
            spread = (hi - lo) / lo if lo else 0.0
            rows.append({"sku": sku, "prices": prices, "min": lo, "max": hi, "spread_pct": round(spread, 4),
                         "flag": len(prices) > 1 and spread > threshold})
        return rows
