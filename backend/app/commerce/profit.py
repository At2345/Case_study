"""Profit: contribution margin per SKU and channel after channel fees, cost of goods and returns.

revenue      = quantity x line price (order lines from the channels)
fees         = revenue x channel fee (Pricing fee table: saved value or channel-type default)
cost of goods= quantity x item landed cost (missing costs are flagged, never guessed)
returns      = refunds recorded in Returns
contribution = revenue - fees - cost of goods - returns
Orders without lines (e.g. Amazon, whose order items need a separate call) count under "(no lines)".
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from app.commerce.store import CommerceStore

CANCELLED = {"cancelled", "canceled", "refunded", "CANCELED", "Canceled"}
GROUPS = ("sku", "channel", "sku_channel")


class Profit:
    def __init__(self, store: CommerceStore, hub: Any, pricing: Any) -> None:
        self.store, self.hub, self.pricing = store, hub, pricing

    def margins(self, tenant: str, days: int = 30, group_by: str = "sku") -> Dict[str, Any]:
        if group_by not in GROUPS:
            raise ValueError(f"group_by must be one of {list(GROUPS)}")
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        fees = self.pricing.fees(tenant)
        costs = {i["sku"]: i.get("cost") for i in self.store.list(tenant, "item")}
        names = {c["id"]: c["name"] for c in self.hub.store.list_connections(tenant)}
        rows: Dict[str, Dict[str, Any]] = {}
        weekly: Dict[str, float] = defaultdict(float)
        currencies = set()

        def bucket(sku: str, cid: str) -> Dict[str, Any]:
            key = {"sku": sku, "channel": cid, "sku_channel": f"{sku}|{cid}"}[group_by]
            if key not in rows:
                rows[key] = {"key": key, "sku": sku if group_by != "channel" else None,
                             "channel": names.get(cid, cid) if group_by != "sku" else None,
                             "units": 0.0, "revenue": 0.0, "fees": 0.0, "cogs": 0.0, "returns": 0.0, "missing_cost_units": 0.0}
            return rows[key]

        for o in self.hub.store.orders_between(tenant, since=since):
            if o.get("status") in CANCELLED:
                continue
            cid, fee = o["connection_id"], fees.get(o["connection_id"], 0.0)
            currencies.add(o.get("currency") or "?")
            created = o.get("created_at") or since
            week = datetime.fromisoformat(created.replace("Z", "+00:00")).strftime("%G-W%V")
            lines = [line for line in o["lines"] if line.get("sku")]
            if not lines:
                b = bucket("(no lines)", cid)
                revenue = float(o.get("total") or 0)
                b["revenue"] += revenue
                b["fees"] += revenue * fee
                weekly[week] += revenue
                continue
            for line in lines:
                qty, price = float(line.get("quantity") or 0), float(line.get("price") or 0)
                revenue = qty * price
                b = bucket(line["sku"], cid)
                b["units"] += qty
                b["revenue"] += revenue
                b["fees"] += revenue * fee
                cost = costs.get(line["sku"])
                if cost is None:
                    b["missing_cost_units"] += qty
                else:
                    b["cogs"] += qty * float(cost)
                weekly[week] += revenue

        for r in self.store.list(tenant, "return"):
            if r.get("status") == "requested":
                continue  # not arrived yet: no refund booked
            if r.get("created_at", "") >= since and r.get("refund_amount"):
                bucket(r["sku"], r.get("connection_id") or "(manual)")["returns"] += float(r["refund_amount"])

        out = []
        for b in rows.values():
            contribution = b["revenue"] - b["fees"] - b["cogs"] - b["returns"]
            out.append({**{k: (round(v, 2) if isinstance(v, float) else v) for k, v in b.items()},
                        "contribution": round(contribution, 2),
                        "margin_pct": round(contribution / b["revenue"], 4) if b["revenue"] else None})
        out.sort(key=lambda r: r["contribution"])
        totals = {k: round(sum(r[k] for r in out), 2) for k in ("revenue", "fees", "cogs", "returns", "contribution")}
        totals["margin_pct"] = round(totals["contribution"] / totals["revenue"], 4) if totals["revenue"] else None
        return {"days": days, "group_by": group_by, "currencies": sorted(currencies), "totals": totals, "rows": out,
                "weekly_revenue": [{"week": w, "revenue": round(v, 2)} for w, v in sorted(weekly.items())],
                "warnings": (["Several currencies are mixed; totals are not converted."] if len(currencies) > 1 else [])
                + (["Some units have no landed cost; their margin is overstated."] if any(r["missing_cost_units"] for r in out) else [])}
