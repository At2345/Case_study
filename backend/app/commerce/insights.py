"""Customer insights: RFM segments, lifetime value, churn risk, tags and a timeline.

RFM scores (1-5) rank customers by quintile on Recency (days since last order, lower is better),
Frequency (orders) and Monetary (revenue). Segments follow the common RFM grid (Champions, Loyal, ...).
Expected 12-month value = average order value x orders per year (tenure at least 90 days) x a retention
factor from churn risk. Churn risk compares the days since the last order with the customer's own typical
gap between orders (one-time buyers: 120 days). All figures are computed here, from channel orders.
"""
from __future__ import annotations

from bisect import bisect_left
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.commerce.crm import customer_key

SEGMENTS = [  # (name, test on r, f, m), first match wins
    ("Champions", lambda r, f, m: r >= 4 and f >= 4),
    ("Can't lose them", lambda r, f, m: r <= 2 and f >= 4 and m >= 4),
    ("Loyal", lambda r, f, m: f >= 4),
    ("At risk", lambda r, f, m: r <= 2 and f >= 3),
    ("New", lambda r, f, m: r >= 4 and f <= 1),
    ("Promising", lambda r, f, m: r >= 4 and f <= 3),
    ("Hibernating", lambda r, f, m: r <= 2),
    ("Needs attention", lambda r, f, m: True),
]
ADVICE = {
    "Champions": "Reward them; ask for reviews; early access to new products.",
    "Can't lose them": "High spenders gone quiet: personal win-back offer.",
    "Loyal": "Upsell and loyalty perks.",
    "At risk": "Regular buyers slipping away: reminder or limited offer.",
    "New": "Welcome series; second-purchase incentive.",
    "Promising": "Recommend related products to build the habit.",
    "Hibernating": "Low-cost reactivation only; do not over-discount.",
    "Needs attention": "Segment-specific campaign; watch the next order.",
}
RETENTION = {"low": 0.85, "medium": 0.55, "high": 0.2}


def _dt(v: str) -> datetime:
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def quintile(values: List[float], value: float, higher_is_better: bool = True) -> int:
    """1-5 by rank among all customers (ties share the lower rank). `values` must be sorted."""
    if not values:
        return 3
    pct = bisect_left(values, value) / len(values)
    score = 1 + min(int(pct * 5), 4)
    return score if higher_is_better else 6 - score


class CustomerInsights:
    def __init__(self, store: Any, crm: Any, hub: Any) -> None:
        self.store, self.crm, self.hub = store, crm, hub

    def _profiles(self, tenant: str) -> Dict[str, Dict[str, Any]]:
        return {d["id"]: d for d in self.store.list(tenant, "customer")}

    def scored(self, tenant: str, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
        now = now or datetime.now(timezone.utc)
        rows = self.crm.customers(tenant, limit=1_000_000)
        dates: Dict[str, List[datetime]] = {}
        for o in self.crm._orders(tenant):
            key = customer_key(o.get("customer"), o["connection_id"])
            if key and o.get("created_at") and o.get("status") not in ("Canceled", "cancelled", "canceled"):
                dates.setdefault(key, []).append(_dt(o["created_at"]))
        for c in rows:
            c["monetary"] = round(sum(c["revenue"].values()), 2)
            c["recency_days"] = (now - _dt(c["last_order_at"])).days if c.get("last_order_at") else None
        rec = sorted(c["recency_days"] for c in rows if c["recency_days"] is not None)
        freq = sorted(c["orders"] for c in rows)
        mon = sorted(c["monetary"] for c in rows)
        profiles = self._profiles(tenant)
        for c in rows:
            r = quintile(rec, c["recency_days"], higher_is_better=False) if c["recency_days"] is not None else 1
            f, m = quintile(freq, c["orders"]), quintile(mon, c["monetary"])
            c["rfm"] = {"r": r, "f": f, "m": m, "code": f"{r}{f}{m}"}
            c["segment"] = next(name for name, test in SEGMENTS if test(r, f, m))
            ds = sorted(dates.get(c["key"], []))
            gaps = [(b - a).days for a, b in zip(ds, ds[1:]) if (b - a).days > 0]
            typical = sum(gaps) / len(gaps) if gaps else None
            rd = c["recency_days"] or 0
            if typical:
                risk = "high" if rd > 2.5 * typical else ("medium" if rd > 1.3 * typical else "low")
            else:
                risk = "high" if rd > 180 else ("medium" if rd > 120 else "low")
            tenure_days = max((now - ds[0]).days, 90) if ds else 90
            aov = c["monetary"] / c["orders"] if c["orders"] else 0
            per_year = c["orders"] * 365 / tenure_days
            c["churn_risk"] = risk
            c["typical_gap_days"] = round(typical, 1) if typical else None
            c["next_order_expected"] = (ds[-1] + timedelta(days=typical)).date().isoformat() if typical and ds else None
            c["average_order_value"] = round(aov, 2)
            c["clv_12m"] = round(aov * per_year * RETENTION[risk], 2)
            p = profiles.get(c["key"], {})
            c["tags"], c["note"] = p.get("tags", []), p.get("note")
        return rows

    def segments(self, tenant: str) -> Dict[str, Any]:
        rows = self.scored(tenant)
        total_rev = sum(c["monetary"] for c in rows) or 1
        out = []
        for name, _ in SEGMENTS:
            mine = [c for c in rows if c["segment"] == name]
            if not mine:
                continue
            rev = sum(c["monetary"] for c in mine)
            out.append({"segment": name, "customers": len(mine), "revenue": round(rev, 2), "revenue_share": round(rev / total_rev, 3),
                        "clv_12m": round(sum(c["clv_12m"] for c in mine), 2), "advice": ADVICE[name],
                        "high_churn_risk": sum(1 for c in mine if c["churn_risk"] == "high")})
        repeat = sum(1 for c in rows if c["orders"] > 1)
        return {"segments": out, "customers": len(rows), "repeat_rate": round(repeat / len(rows), 3) if rows else None,
                "clv_12m": round(sum(c["clv_12m"] for c in rows), 2)}

    def save_profile(self, tenant: str, key: str, tags: List[str], note: Optional[str], user: str) -> Dict[str, Any]:
        if not any(c["key"] == key for c in self.crm.customers(tenant, limit=1_000_000)):
            raise KeyError(f"customer {key} not found")
        clean = sorted({str(t).strip()[:30] for t in tags if str(t).strip()})[:20]
        return self.store.put(tenant, "customer", key, {"tags": clean, "note": (note or "").strip()[:2000] or None, "by": user})

    def detail(self, tenant: str, key: str) -> Dict[str, Any]:
        base = self.crm.customer(tenant, key)  # KeyError -> 404
        scored = next((c for c in self.scored(tenant) if c["key"] == key), {})
        events = [{"at": o.get("created_at"), "type": "order", "text": f"Order {o['external_id']} · {o.get('total')} {o.get('currency') or ''}",
                   "ref": f"{o['connection_id']}:{o['external_id']}"} for o in base["orders_list"]]
        events += [{"at": k.get("created_at"), "type": "case", "text": f"Case: {k['subject']} ({k['status']})", "ref": k["id"]} for k in base["cases"]]
        events += [{"at": r.get("created_at"), "type": "return", "text": f"Return {r['sku']} × {r['quantity']} ({r['status']})", "ref": r["id"]}
                   for r in self.store.list(tenant, "return", lambda d: d.get("customer_key") == key)]
        events.sort(key=lambda e: e["at"] or "", reverse=True)
        keep = ("rfm", "segment", "churn_risk", "typical_gap_days", "next_order_expected", "average_order_value", "clv_12m",
                "monetary", "recency_days", "tags", "note")
        return {**base, **{k: scored.get(k) for k in keep}, "advice": ADVICE.get(scored.get("segment", ""), ""), "timeline": events}
