"""Pricing: rules with margin floors that include channel fees, proposals, apply to channels, consistency.

floor = landed cost x (1 + minimum margin) / (1 - channel fee)
ceiling = max price, or landed cost x (1 + max markup) / (1 - fee)
Target by strategy: cost plus markup, fixed, item list price, or competitor (lowest competitor price minus an
undercut; Amazon Buy Box from the SP-API or prices you import). Then, in this order: a running promotion's
price discount, stock cover (overstock: discount; nearly out of stock: raise), then ceiling and floor.
The floor always wins. Prices the hub last applied are remembered per channel and SKU, so proposals show changes.
"""
from __future__ import annotations

import csv
import io
import math
from datetime import datetime, timezone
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
    strategy: str = Field("cost_plus", pattern="^(cost_plus|fixed|list|competitor)$")
    markup_pct: float = Field(0.5, ge=0, le=20, description="cost_plus: 0.5 = cost + 50%")
    price: Optional[float] = Field(None, gt=0, description="fixed price")
    min_margin_pct: float = Field(0.1, ge=0, le=5, description="0.1 = at least 10% over landed cost after fees")
    rounding: str = Field("99", pattern="^(none|99|95|50|whole)$")
    undercut_pct: float = Field(0.0, ge=0, le=0.5, description="competitor: go this share below the lowest competitor")
    undercut_amount: float = Field(0.0, ge=0, le=1000, description="competitor: and/or this amount below")
    max_price: Optional[float] = Field(None, gt=0, description="ceiling: never publish above")
    max_markup_pct: Optional[float] = Field(None, ge=0, le=50, description="ceiling as cost + markup after fees")
    overstock_days: Optional[int] = Field(None, ge=1, le=730, description="more cover than this -> discount")
    overstock_discount_pct: float = Field(0.0, ge=0, le=0.9)
    understock_days: Optional[int] = Field(None, ge=1, le=365, description="less cover than this -> raise")
    understock_raise_pct: float = Field(0.0, ge=0, le=2)


def _with_defaults(rule: Dict[str, Any]) -> Dict[str, Any]:
    """Rules saved before a field existed get its default."""
    return {**{k: f.get_default(call_default_factory=True) for k, f in PriceRule.model_fields.items() if not f.is_required()}, **rule}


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
        self.demand: Any = None  # set by Commerce: velocity and promotions
        self.inventory: Any = None  # set by Commerce: available stock

    # ------------------------------------------------------------------ competitor prices
    def competitor_prices(self, tenant: str) -> List[Dict[str, Any]]:
        return sorted(self.store.list(tenant, "competitor_price"), key=lambda r: (r["sku"], r["price"]))

    def save_competitor_price(self, tenant: str, data: Dict[str, Any], source: str = "manual") -> Dict[str, Any]:
        sku, competitor = str(data.get("sku") or "").strip(), str(data.get("competitor") or "").strip()[:60]
        price, cid = float(data.get("price")), (data.get("connection_id") or None)
        if not sku or not competitor or not 0 < price < 1_000_000:
            raise ValueError("sku, competitor and a positive price are required")
        if cid:
            self.hub.store.get_connection(tenant, cid)
        key = f"{cid or 'any'}:{sku}:{competitor}"
        return self.store.put(tenant, "competitor_price", key, {"sku": sku, "competitor": competitor, "price": round(price, 2),
                                                                "connection_id": cid, "currency": data.get("currency") or "EUR",
                                                                "source": source, "ours": bool(data.get("ours")), "seen_at": now_iso()})

    def import_competitor_csv(self, tenant: str, text: str) -> Dict[str, Any]:
        reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
        if not reader.fieldnames or not {"sku", "competitor", "price"} <= set(reader.fieldnames):
            raise ValueError("columns needed: sku, competitor, price (optional: connection_id, currency)")
        saved, errors = 0, []
        for n, row in enumerate(reader, start=2):
            try:
                self.save_competitor_price(tenant, {**row, "price": (row.get("price") or "").replace(",", ".")}, "import")
                saved += 1
            except (KeyError, ValueError, TypeError) as exc:
                errors.append({"row": n, "error": str(exc.args[0]) if exc.args else str(exc)})
        return {"saved": saved, "errors": errors[:200]}

    def refresh_competitors(self, tenant: str) -> Dict[str, Any]:
        """Ask every channel that offers it (Amazon SP-API competitive pricing, demo channels) for current offers."""
        fetched, errors = 0, []
        for conn in self.hub.store.list_connections(tenant):
            if not conn["enabled"]:
                continue
            skus = sorted({r["sku"] for r in self.hub.store.inventory(tenant, conn["id"])})
            if not skus:
                continue
            try:
                rows = self.hub.competitive_prices(tenant, conn["id"], skus)
            except NotImplementedError:
                continue
            except Exception as exc:  # one channel failing must not stop the others
                errors.append({"connection_id": conn["id"], "error": str(exc)[:200]})
                continue
            for r in rows:
                self.save_competitor_price(tenant, {**r, "connection_id": conn["id"]}, "channel")
                fetched += 1
        return {"fetched": fetched, "errors": errors}

    def _lowest_competitor(self, comps: List[Dict[str, Any]], sku: str, cid: str) -> Optional[Dict[str, Any]]:
        mine = [c for c in comps if c["sku"] == sku and not c.get("ours") and c.get("connection_id") in (cid, None)]
        specific = [c for c in mine if c.get("connection_id") == cid]
        pool = specific or mine
        return min(pool, key=lambda c: c["price"]) if pool else None

    def _cover(self, tenant: str) -> Dict[str, Optional[float]]:
        """Days of cover per SKU: available stock / expected daily sales (forecast, else last 30 days)."""
        avail: Dict[str, float] = {}
        if self.inventory is not None and self.inventory.has_ledger(tenant):
            avail = self.inventory.available(tenant)
        else:
            for r in self.hub.store.inventory(tenant):
                avail[r["sku"]] = max(avail.get(r["sku"], 0.0), float(r["quantity"]))
        daily: Dict[str, float] = {}
        if self.demand is not None:
            for r in self.demand.forecast(tenant)["rows"]:
                if r["method"]:
                    daily[r["sku"]] = r["next_4w"] / 28
        out: Dict[str, Optional[float]] = {}
        for sku, q in avail.items():
            d = daily.get(sku)
            out[sku] = round(q / d, 1) if d and d > 0 else None
        return out

    def _active_promotions(self, tenant: str) -> List[Dict[str, Any]]:
        if self.demand is None:
            return []
        today = datetime.now(timezone.utc).date().isoformat()
        return [p for p in self.demand.promotions(tenant) if p.get("price_discount_pct") and p["start"] <= today <= p["end"]]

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
        comps = self.competitor_prices(tenant)
        needs_cover = any(r.get("overstock_days") or r.get("understock_days") for r in rules)
        cover = self._cover(tenant) if needs_cover else {}
        promos = self._active_promotions(tenant)
        out = []
        for row in self.hub.store.inventory(tenant):  # a SKU is "listed" on a channel when the channel reports stock
            cid, sku = row["connection_id"], row["sku"]
            item, conn = items.get(sku), writable.get(cid)
            if item is None or conn is None:
                continue
            rule = self._match(rules, item, cid)
            if rule is None:
                continue
            rule = _with_defaults(rule)
            fee = fees.get(cid, 0.0)
            cost = item.get("cost")
            reason, notes = None, []
            competitor = self._lowest_competitor(comps, sku, cid)
            if rule["strategy"] == "fixed":
                target = float(rule["price"])
            elif rule["strategy"] == "list":
                target = item.get("price")
                if target is None:
                    reason = "item has no list price"
            elif rule["strategy"] == "competitor" and competitor:
                target = competitor["price"] * (1 - rule["undercut_pct"]) - rule["undercut_amount"]
                notes.append(f"{competitor['competitor']} {competitor['price']:.2f}")
            else:
                target = cost * (1 + rule["markup_pct"]) / (1 - fee) if cost is not None else None
                if cost is None:
                    reason = "item has no landed cost"
                elif rule["strategy"] == "competitor":
                    notes.append("no competitor price: cost plus")
            if target is None:
                out.append({"connection_id": cid, "channel": conn["name"], "sku": sku, "rule": rule["name"],
                            "status": "skipped", "reason": reason})
                continue
            for p in promos:
                if (sku in p["skus"] or (p.get("category") and p["category"] == item.get("category"))) and \
                        (not p["connection_ids"] or cid in p["connection_ids"]):
                    target *= 1 - p["price_discount_pct"]
                    notes.append(f"promotion {p['name']} -{p['price_discount_pct']:.0%}")
                    break
            days = cover.get(sku)
            if days is not None and rule["overstock_days"] and days > rule["overstock_days"] and rule["overstock_discount_pct"]:
                target *= 1 - rule["overstock_discount_pct"]
                notes.append(f"overstock ({days:g} days) -{rule['overstock_discount_pct']:.0%}")
            elif days is not None and rule["understock_days"] and days < rule["understock_days"] and rule["understock_raise_pct"]:
                target *= 1 + rule["understock_raise_pct"]
                notes.append(f"low cover ({days:g} days) +{rule['understock_raise_pct']:.0%}")
            ceiling = rule["max_price"]
            if rule["max_markup_pct"] is not None and cost is not None:
                markup_cap = cost * (1 + rule["max_markup_pct"]) / (1 - fee)
                ceiling = min(ceiling, markup_cap) if ceiling else markup_cap
            if ceiling and target > ceiling:
                target = ceiling
                notes.append(f"capped at {ceiling:.2f}")
            floor = cost * (1 + rule["min_margin_pct"]) / (1 - fee) if cost is not None else None
            raised = floor is not None and target < floor
            if raised:
                notes.append("held at margin floor")
            price = round_price(max(target, floor or 0), rule["rounding"])
            if ceiling and price > ceiling and not raised:
                price = math.floor(ceiling * 100 + 1e-6) / 100  # rounding must not break the ceiling
            last = (state.get(f"{cid}:{sku}") or {}).get("price")
            out.append({"connection_id": cid, "channel": conn["name"], "sku": sku, "rule": rule["name"], "fee_pct": fee,
                        "cost": cost, "floor": round(floor, 2) if floor is not None else None, "price": price,
                        "ceiling": round(ceiling, 2) if ceiling else None, "current": last, "raised_to_floor": raised,
                        "competitor": {"name": competitor["competitor"], "price": competitor["price"]} if competitor else None,
                        "cover_days": days, "notes": notes,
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
