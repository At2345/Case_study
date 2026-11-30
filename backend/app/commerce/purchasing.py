"""Purchasing: reorder suggestions, purchase orders from suggestions, supplier scorecards.

suggested = ceil(max(0, velocity x (lead time + safety days + cover days) - on hand - on order))
velocity  = units sold over the last `window_days` across channels / window_days
on hand   = channel stock; "pooled" (default) takes the highest channel figure because stock-sync
            automations mirror one pool to every channel; "separate" adds channels up (e.g. FBA + own DC)
on order  = remaining quantity on open purchase orders
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.commerce.store import CommerceStore

OPEN_PO = ("sent", "acknowledged", "shipped", "partially_received")
CANCELLED = {"cancelled", "canceled", "refunded", "CANCELED", "Canceled"}


def _dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


class Purchasing:
    def __init__(self, store: CommerceStore, hub: Any, erp: Any) -> None:
        self.store, self.hub, self.erp = store, hub, erp
        self.inventory: Any = None  # set by Commerce: when a stock ledger exists it replaces channel stock
        self.demand: Any = None  # set by Commerce: the shop demand forecast replaces past velocity

    def settings(self, tenant: str) -> Dict[str, Any]:
        doc = self.store.find(tenant, "setting", "purchasing") or {}
        return {"stock_mode": doc.get("stock_mode", "pooled"), "safety_days": int(doc.get("safety_days", 7)),
                "cover_days": int(doc.get("cover_days", 30)), "window_days": int(doc.get("window_days", 30)),
                "demand_source": doc.get("demand_source", "forecast")}

    def save_settings(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        merged = {**self.settings(tenant), **data}
        if merged["stock_mode"] not in ("pooled", "separate"):
            raise ValueError("stock_mode must be pooled or separate")
        if merged["demand_source"] not in ("forecast", "history"):
            raise ValueError("demand_source must be forecast or history")
        for k in ("safety_days", "cover_days", "window_days"):
            if not 0 <= int(merged[k]) <= 365 or (k == "window_days" and int(merged[k]) < 1):
                raise ValueError(f"{k} must be between {1 if k == 'window_days' else 0} and 365")
            merged[k] = int(merged[k])
        self.store.put(tenant, "setting", "purchasing", merged)
        return self.settings(tenant)

    def _sold(self, tenant: str, window_days: int) -> Dict[str, float]:
        since = (datetime.now(timezone.utc) - timedelta(days=window_days)).isoformat()
        sold: Dict[str, float] = defaultdict(float)
        for o in self.hub.store.orders_between(tenant, since=since):
            if o.get("status") in CANCELLED:
                continue
            for line in o["lines"]:
                if line.get("sku"):
                    sold[line["sku"]] += float(line.get("quantity") or 0)
        return sold

    def _on_hand(self, tenant: str, mode: str) -> Dict[str, float]:
        if self.inventory is not None and self.inventory.has_ledger(tenant):
            return self.inventory.available(tenant)
        per: Dict[str, List[float]] = defaultdict(list)
        for row in self.hub.store.inventory(tenant):
            per[row["sku"]].append(float(row["quantity"]))
        return {sku: (max(q) if mode == "pooled" else sum(q)) for sku, q in per.items()}

    def _on_order(self, tenant: str) -> Dict[str, float]:
        out: Dict[str, float] = defaultdict(float)
        for po in self.erp.purchase_orders(tenant):
            if po["status"] in OPEN_PO:
                for line in po["lines"]:
                    out[line["sku"]] += max(line["quantity"] - line.get("received", 0), 0)
        return out

    def suggestions(self, tenant: str) -> Dict[str, Any]:
        cfg = self.settings(tenant)
        sold, on_hand, on_order = self._sold(tenant, cfg["window_days"]), self._on_hand(tenant, cfg["stock_mode"]), self._on_order(tenant)
        suppliers = {s["id"]: s for s in self.erp.suppliers(tenant)}
        weekly: Dict[str, List[float]] = {}
        use_forecast = cfg["demand_source"] == "forecast" and self.demand is not None
        if use_forecast:
            longest = max([s["lead_time_days"] for s in suppliers.values()] + [0]) + cfg["safety_days"] + cfg["cover_days"]
            weekly = self.demand.component_weekly(tenant, -(-longest // 7) + 1)
        from app.commerce.demand import units_over
        rows = []
        parents = {i.get("parent_sku") for i in self.erp.items(tenant) if i.get("parent_sku")}
        for item in self.erp.items(tenant):
            if item.get("components") or item["sku"] in parents:
                continue  # kits are bought as their components; variant parents are not stocked
            sku, supplier = item["sku"], suppliers.get(item.get("supplier_id") or "")
            have, coming = on_hand.get(sku, 0.0), on_order.get(sku, 0.0)
            lead = supplier["lead_time_days"] if supplier else None
            horizon = (lead or 0) + cfg["safety_days"] + cfg["cover_days"]
            if use_forecast and sku in weekly:
                target = units_over(weekly[sku], horizon)
                velocity = units_over(weekly[sku], 28) / 28
            else:
                velocity = sold.get(sku, 0.0) / cfg["window_days"]
                target = velocity * horizon
            qty = math.ceil(max(0.0, target - have - coming)) if supplier else 0
            cover = round(have / velocity, 1) if velocity > 0 else None
            rows.append({
                "sku": sku, "name": item["name"], "supplier_id": item.get("supplier_id"),
                "supplier_name": supplier["name"] if supplier else None, "lead_time_days": lead,
                "daily_velocity": round(velocity, 3), "on_hand": have, "on_order": coming,
                "days_of_cover": cover, "target_units": round(target, 1), "suggested_quantity": qty,
                "demand": "forecast" if use_forecast and sku in weekly else "history",
                "urgent": bool(supplier and velocity > 0 and cover is not None and cover < (lead or 0)),
                "note": None if supplier else "no supplier on the item",
            })
        rows.sort(key=lambda r: (not r["urgent"], -r["suggested_quantity"], r["sku"]))
        return {"settings": cfg, "suggestions": rows}

    def create_pos(self, tenant: str, user: str, skus: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Draft one purchase order per supplier for the suggested quantities (optionally only some SKUs)."""
        by_supplier: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for row in self.suggestions(tenant)["suggestions"]:
            if row["suggested_quantity"] <= 0 or not row["supplier_id"]:
                continue
            if skus is not None and row["sku"] not in skus:
                continue
            by_supplier[row["supplier_id"]].append({"sku": row["sku"], "quantity": row["suggested_quantity"]})
        return [self.erp.create_po(tenant, sid, lines, user, source="reorder") for sid, lines in by_supplier.items()]

    def scorecards(self, tenant: str) -> List[Dict[str, Any]]:
        cards = []
        pos = self.erp.purchase_orders(tenant)
        for s in self.erp.suppliers(tenant):
            mine = [p for p in pos if p["supplier_id"] == s["id"] and p["status"] != "draft"]
            done = [p for p in mine if p["status"] == "received" and p.get("sent_at") and p.get("received_at")]
            lead_actual = [(_dt(p["received_at"]) - _dt(p["sent_at"])).total_seconds() / 86400 for p in done]
            on_time = [d <= s["lead_time_days"] + 1e-9 for d in lead_actual]
            # fill rate only over finished orders; in-flight POs are not "short"
            ordered = sum(line["quantity"] for p in done for line in p["lines"])
            received = sum(line.get("received", 0) for p in done for line in p["lines"])
            edi_sent = [p for p in mine if p.get("sent_via") == "edi" and p["status"] != "cancelled"]
            cards.append({
                "supplier_id": s["id"], "name": s["name"], "purchase_orders": len(mine), "received": len(done),
                "on_time_rate": round(sum(on_time) / len(on_time), 3) if on_time else None,
                "avg_lead_days": round(sum(lead_actual) / len(lead_actual), 1) if lead_actual else None,
                "promised_lead_days": s["lead_time_days"],
                "fill_rate": round(received / ordered, 3) if ordered and done else None,
                "ack_rate": round(sum(1 for p in edi_sent if p.get("ack")) / len(edi_sent), 3) if edi_sent else None,
                "open_value": round(sum(p["total"] for p in mine if p["status"] in OPEN_PO), 2),
            })
        return cards
