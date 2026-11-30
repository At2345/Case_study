"""Profit: contribution margins per SKU and channel (CM1, CM2, CM3) and break-even ROAS.

CM1 = revenue - channel fees (commission) - cost of goods (landed cost)
CM2 = CM1 - shipping - packaging - payment fees - refunds
CM3 = CM2 - advertising
Break-even ROAS = revenue / CM2 (ad spend above revenue/ROAS turns the SKU loss-making); ROAS = revenue / ads.

Costs come from a cost model you set (shipping per order by warehouse or country, packaging per order, payment
fees for own shops); nothing is invented: until you set them they are 0 and the result says so. Order-level costs
are split over the order's lines by revenue. Ad spend is imported (CSV) per day, optionally per channel or SKU;
spend without a SKU is split by revenue within its channel (or across all channels).
Orders without lines (e.g. Amazon, whose items need a separate call) count under "(no lines)".
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.channels.connectors.demo import effective_type
from app.commerce.store import CommerceStore, new_id

CANCELLED = {"cancelled", "canceled", "refunded", "CANCELED", "Canceled"}
GROUPS = ("sku", "channel", "sku_channel")
SHOP_TYPES = ("shopify", "woocommerce")  # marketplaces include payment in their commission


class CostModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    shipping_per_order: float = Field(0.0, ge=0, le=1000)
    shipping_by_country: Dict[str, float] = Field(default_factory=dict)
    shipping_by_warehouse: Dict[str, float] = Field(default_factory=dict)
    packaging_per_order: float = Field(0.0, ge=0, le=100)
    payment_fee_pct: float = Field(0.0, ge=0, le=0.2, description="own shops only, e.g. 0.015")
    payment_fee_fixed: float = Field(0.0, ge=0, le=5, description="per own-shop order, e.g. 0.25")


class Profit:
    def __init__(self, store: CommerceStore, hub: Any, pricing: Any) -> None:
        self.store, self.hub, self.pricing = store, hub, pricing

    # ------------------------------------------------------------------ cost model and ad spend
    def cost_model(self, tenant: str) -> Dict[str, Any]:
        doc = self.store.find(tenant, "setting", "cost_model") or {}
        return CostModel.model_validate({k: v for k, v in doc.items() if k in CostModel.model_fields}).model_dump()

    def save_cost_model(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        model = CostModel.model_validate({**self.cost_model(tenant), **data}).model_dump()
        for table in ("shipping_by_country", "shipping_by_warehouse"):
            for k, v in model[table].items():
                if not 0 <= float(v) <= 1000:
                    raise ValueError(f"{table}: {k} must be between 0 and 1000")
        model["shipping_by_country"] = {k.upper(): float(v) for k, v in model["shipping_by_country"].items()}
        self.store.put(tenant, "setting", "cost_model", model)
        return self.cost_model(tenant)

    def ad_spend(self, tenant: str, days: int = 90) -> List[Dict[str, Any]]:
        since = (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()
        return sorted(self.store.list(tenant, "ad_spend", lambda d: d["date"] >= since), key=lambda d: d["date"], reverse=True)

    def import_ad_spend(self, tenant: str, text: str) -> Dict[str, Any]:
        """CSV columns: date (YYYY-MM-DD), amount; optional: channel (connection id or name), sku, campaign."""
        reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
        if not reader.fieldnames or not {"date", "amount"} <= set(reader.fieldnames):
            raise ValueError("columns needed: date, amount (optional: channel, sku, campaign)")
        conns = self.hub.store.list_connections(tenant)
        by_name = {c["name"].lower(): c["id"] for c in conns} | {c["id"]: c["id"] for c in conns}
        rows, errors = [], []
        for n, row in enumerate(reader, start=2):
            try:
                day = date.fromisoformat((row.get("date") or "").strip()).isoformat()
                amount = float((row.get("amount") or "").replace(",", "."))
                if not 0 <= amount < 10_000_000:
                    raise ValueError("amount out of range")
                ch = (row.get("channel") or "").strip()
                cid = by_name.get(ch.lower()) or by_name.get(ch) if ch else None
                if ch and not cid:
                    raise ValueError(f"unknown channel {ch}")
                rows.append((new_id(), {"date": day, "amount": round(amount, 2), "connection_id": cid,
                                        "sku": (row.get("sku") or "").strip() or None,
                                        "campaign": (row.get("campaign") or "").strip()[:120] or None}, f"{day}T00:00:00+00:00"))
            except (ValueError, TypeError) as exc:
                errors.append({"row": n, "error": str(exc)})
        self.store.put_bulk(tenant, "ad_spend", rows)
        return {"imported": len(rows), "total": round(sum(r[1]["amount"] for r in rows), 2), "errors": errors[:200]}

    # ------------------------------------------------------------------ margins
    def margins(self, tenant: str, days: int = 30, group_by: str = "sku") -> Dict[str, Any]:
        if group_by not in GROUPS:
            raise ValueError(f"group_by must be one of {list(GROUPS)}")
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        fees = self.pricing.fees(tenant)
        model = self.cost_model(tenant)
        costs = {i["sku"]: i.get("cost") for i in self.store.list(tenant, "item")}
        conns = {c["id"]: c for c in self.hub.store.list_connections(tenant)}
        names = {cid: c["name"] for cid, c in conns.items()}
        fulfil = {f["id"]: f for f in self.store.list(tenant, "fulfilment")}
        rows: Dict[str, Dict[str, Any]] = {}
        weekly: Dict[str, float] = defaultdict(float)
        rev_by: Dict[tuple, float] = defaultdict(float)  # (sku, cid) -> revenue, for ad allocation
        currencies = set()
        fields = ("units", "revenue", "fees", "cogs", "shipping", "packaging", "payment", "returns", "ads", "missing_cost_units")

        def bucket(sku: str, cid: str) -> Dict[str, Any]:
            key = {"sku": sku, "channel": cid, "sku_channel": f"{sku}|{cid}"}[group_by]
            if key not in rows:
                rows[key] = {"key": key, "sku": sku if group_by != "channel" else None,
                             "channel": names.get(cid, cid) if group_by != "sku" else None, **{f: 0.0 for f in fields}}
            return rows[key]

        for o in self.hub.store.orders_between(tenant, since=since):
            if o.get("status") in CANCELLED:
                continue
            cid, fee = o["connection_id"], fees.get(o["connection_id"], 0.0)
            currencies.add(o.get("currency") or "?")
            created = o.get("created_at") or since
            week = datetime.fromisoformat(created.replace("Z", "+00:00")).strftime("%G-W%V")
            f = fulfil.get(f"{cid}:{o['external_id']}") or {}
            if f.get("status") == "cancelled":
                continue
            ship = model["shipping_by_warehouse"].get(f.get("warehouse_id") or "",
                                                      model["shipping_by_country"].get((o.get("country") or "").upper(), model["shipping_per_order"]))
            shop = effective_type(conns.get(cid, {})) in SHOP_TYPES
            order_total = float(o.get("total") or 0)
            payment = (order_total * model["payment_fee_pct"] + model["payment_fee_fixed"]) if shop else 0.0
            lines = [line for line in o["lines"] if line.get("sku")]
            if not lines:
                lines = [{"sku": "(no lines)", "quantity": 0, "price": None, "_total": order_total}]
            line_rev = [float(ln.get("_total", float(ln.get("quantity") or 0) * float(ln.get("price") or 0))) for ln in lines]
            total_rev = sum(line_rev) or 1.0
            for ln, revenue in zip(lines, line_rev):
                share = revenue / total_rev
                qty = float(ln.get("quantity") or 0)
                b = bucket(ln["sku"], cid)
                b["units"] += qty
                b["revenue"] += revenue
                b["fees"] += revenue * fee
                b["shipping"] += ship * share
                b["packaging"] += model["packaging_per_order"] * share
                b["payment"] += payment * share
                cost = costs.get(ln["sku"])
                if ln["sku"] != "(no lines)":
                    if cost is None:
                        b["missing_cost_units"] += qty
                    else:
                        b["cogs"] += qty * float(cost)
                rev_by[(ln["sku"], cid)] += revenue
                weekly[week] += revenue

        for r in self.store.list(tenant, "return"):
            if r.get("status") == "requested":
                continue  # not arrived yet: no refund booked
            if r.get("created_at", "") >= since and r.get("refund_amount"):
                bucket(r["sku"], r.get("connection_id") or "(manual)")["returns"] += float(r["refund_amount"])

        # advertising: SKU-specific spend to that SKU, channel spend by revenue within the channel, the rest by revenue overall
        ads_total = 0.0
        unallocated = 0.0
        for a in self.ad_spend(tenant, days):
            amt = float(a["amount"])
            ads_total += amt
            targets = {k: v for k, v in rev_by.items()
                       if (not a.get("sku") or k[0] == a["sku"]) and (not a.get("connection_id") or k[1] == a["connection_id"])}
            total = sum(targets.values())
            if not total:
                unallocated += amt
                continue
            for (sku, cid), rev in targets.items():
                bucket(sku, cid)["ads"] += amt * rev / total

        out = []
        for b in rows.values():
            cm1 = b["revenue"] - b["fees"] - b["cogs"]
            cm2 = cm1 - b["shipping"] - b["packaging"] - b["payment"] - b["returns"]
            cm3 = cm2 - b["ads"]
            rev = b["revenue"]
            out.append({**{k: (round(v, 2) if isinstance(v, float) else v) for k, v in b.items()},
                        "cm1": round(cm1, 2), "cm2": round(cm2, 2), "cm3": round(cm3, 2), "contribution": round(cm3, 2),
                        "cm1_pct": round(cm1 / rev, 4) if rev else None, "cm2_pct": round(cm2 / rev, 4) if rev else None,
                        "margin_pct": round(cm3 / rev, 4) if rev else None,
                        "roas": round(rev / b["ads"], 2) if b["ads"] else None,
                        "break_even_roas": round(rev / cm2, 2) if cm2 > 0 else None})
        out.sort(key=lambda r: r["cm3"])
        keys = ("revenue", "fees", "cogs", "shipping", "packaging", "payment", "returns", "ads", "cm1", "cm2", "cm3")
        totals = {k: round(sum(r[k] for r in out), 2) for k in keys}
        totals["contribution"] = totals["cm3"]
        totals["margin_pct"] = round(totals["cm3"] / totals["revenue"], 4) if totals["revenue"] else None
        totals["roas"] = round(totals["revenue"] / totals["ads"], 2) if totals["ads"] else None
        totals["break_even_roas"] = round(totals["revenue"] / totals["cm2"], 2) if totals["cm2"] > 0 else None
        configured = any([model["shipping_per_order"], model["shipping_by_country"], model["shipping_by_warehouse"],
                          model["packaging_per_order"], model["payment_fee_pct"], model["payment_fee_fixed"]])
        warnings = (["Several currencies are mixed; totals are not converted."] if len(currencies) > 1 else []) \
            + (["Some units have no landed cost; their margin is overstated."] if any(r["missing_cost_units"] for r in out) else []) \
            + ([] if configured else ["Shipping, packaging and payment costs are not set yet (Profit → Costs); CM2 equals CM1 minus refunds."]) \
            + ([f"{unallocated:.2f} of ad spend matched no sales in this period."] if unallocated else [])
        return {"days": days, "group_by": group_by, "currencies": sorted(currencies), "totals": totals, "rows": out,
                "weekly_revenue": [{"week": w, "revenue": round(v, 2)} for w, v in sorted(weekly.items())],
                "ads_total": round(ads_total, 2), "warnings": warnings}
