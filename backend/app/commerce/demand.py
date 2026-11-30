"""Shop demand planning: weekly forecasts per SKU from channel orders.

Per SKU the method with the lowest backtest error wins (WAPE on the last 6 weeks, fitted on the weeks before):
moving average (8 weeks), simple exponential smoothing, damped-trend Holt, and seasonal naive (same week last
year, scaled to the current level) once a year of history exists. The forecast then gets:
- promotions: uplift for the share of days a promotion covers in each week (only for the channels it runs on);
- planner adjustments: a percentage per SKU (consensus overlay, kept with who set it and why);
- new products: with under 4 weeks of history, the forecast of a similar item (attribute like_sku) x a factor.
Purchasing reads the forecast (kits expanded to their components) instead of past velocity.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field

from app.commerce.store import CommerceStore, new_id, now_iso

CANCELLED = {"cancelled", "canceled", "refunded", "CANCELED", "Canceled"}
HISTORY_WEEKS = 104
HORIZON_WEEKS = 13
HOLDOUT = 6


class Promotion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    start: date
    end: date
    uplift_pct: float = Field(ge=-0.9, le=10, description="0.3 = +30% units while it runs")
    skus: List[str] = Field(default_factory=list, max_length=500)
    category: Optional[str] = Field(None, max_length=120)
    connection_ids: List[str] = Field(default_factory=list, max_length=50)
    price_discount_pct: float = Field(0.0, ge=0, le=0.9, description="Pricing lowers the price this much while it runs")


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


# ---------------------------------------------------------------------- methods (pure functions)
def moving_average(y: List[float], h: int, n: int = 8) -> List[float]:
    tail = y[-n:] or [0.0]
    return [sum(tail) / len(tail)] * h


def ses(y: List[float], h: int) -> List[float]:
    best, best_sse = 0.0, None
    for alpha in (0.1, 0.2, 0.3, 0.5, 0.7):
        level, sse = y[0], 0.0
        for v in y[1:]:
            sse += (v - level) ** 2
            level = alpha * v + (1 - alpha) * level
        if best_sse is None or sse < best_sse:
            best, best_sse = level, sse
    return [max(best, 0.0)] * h


def holt_damped(y: List[float], h: int, phi: float = 0.9) -> List[float]:
    best, best_sse = None, None
    for alpha in (0.2, 0.4, 0.6):
        for beta in (0.05, 0.1, 0.2):
            level, trend, sse = y[0], (y[min(3, len(y) - 1)] - y[0]) / max(min(3, len(y) - 1), 1), 0.0
            for v in y[1:]:
                pred = level + phi * trend
                sse += (v - pred) ** 2
                new_level = alpha * v + (1 - alpha) * pred
                trend = beta * (new_level - level) + (1 - beta) * phi * trend
                level = new_level
            if best_sse is None or sse < best_sse:
                best, best_sse = (level, trend), sse
    level, trend = best
    out, damp = [], 0.0
    for k in range(1, h + 1):
        damp += phi ** k
        out.append(max(level + damp * trend, 0.0))
    return out


def seasonal_naive(y: List[float], h: int) -> List[float]:
    if len(y) < 60:
        raise ValueError("needs more than a year of history")
    recent, year_ago = sum(y[-8:]), sum(y[-60:-52])
    scale = recent / year_ago if year_ago > 0 else 1.0
    scale = min(max(scale, 0.3), 3.0)
    return [max(y[len(y) - 52 + (k % 52)] * scale, 0.0) for k in range(h)]


METHODS = {"moving_average": moving_average, "ses": ses, "holt": holt_damped, "seasonal_naive": seasonal_naive}


def wape(actual: List[float], pred: List[float]) -> Optional[float]:
    total = sum(actual)
    return round(sum(abs(a - p) for a, p in zip(actual, pred)) / total, 3) if total > 0 else None


def best_fit(y: List[float], h: int) -> Tuple[str, List[float], Optional[float], Dict[str, Optional[float]]]:
    """Pick the method with the lowest WAPE on the holdout, then refit it on all weeks."""
    scores: Dict[str, Optional[float]] = {}
    if len(y) >= HOLDOUT + 8:
        train, test = y[:-HOLDOUT], y[-HOLDOUT:]
        for name, fn in METHODS.items():
            try:
                scores[name] = wape(test, fn(train, HOLDOUT))
            except ValueError:
                continue
    ranked = sorted((s, n) for n, s in scores.items() if s is not None)
    name = ranked[0][1] if ranked else "moving_average"
    return name, [round(v, 2) for v in METHODS[name](y, h)], scores.get(name), scores


class Demand:
    def __init__(self, store: CommerceStore, hub: Any) -> None:
        self.store, self.hub = store, hub

    # ------------------------------------------------------------------ data
    def weekly_history(self, tenant: str, today: Optional[date] = None, weeks: int = HISTORY_WEEKS
                       ) -> Tuple[List[date], Dict[str, List[float]], Dict[str, Dict[str, float]]]:
        """Complete weeks only (the current week is still running). Returns (weeks, units per SKU, channel shares)."""
        today = today or datetime.now(timezone.utc).date()
        this_week = week_start(today)
        first = this_week - timedelta(weeks=weeks)
        index = {first + timedelta(weeks=k): k for k in range(weeks)}
        series: Dict[str, List[float]] = defaultdict(lambda: [0.0] * weeks)
        recent: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for o in self.hub.store.orders_between(tenant, since=first.isoformat(), until=this_week.isoformat()):
            if o.get("status") in CANCELLED or not o.get("created_at"):
                continue
            wk = week_start(datetime.fromisoformat(o["created_at"].replace("Z", "+00:00")).date())
            k = index.get(wk)
            if k is None:
                continue
            for line in o["lines"]:
                if line.get("sku"):
                    q = float(line.get("quantity") or 0)
                    series[line["sku"]][k] += q
                    if k >= weeks - 8:
                        recent[line["sku"]][o["connection_id"]] += q
        shares = {sku: {cid: q / sum(ch.values()) for cid, q in ch.items()} for sku, ch in recent.items() if sum(ch.values())}
        return list(index), dict(series), shares

    def promotions(self, tenant: str) -> List[Dict[str, Any]]:
        return sorted(self.store.list(tenant, "promotion"), key=lambda p: p["start"])

    def save_promotion(self, tenant: str, data: Dict[str, Any], user: str) -> Dict[str, Any]:
        p = Promotion.model_validate(data)
        if p.end < p.start:
            raise ValueError("the promotion ends before it starts")
        if not p.skus and not p.category:
            raise ValueError("choose SKUs or a category")
        pid = data.get("id") or new_id()
        return self.store.put(tenant, "promotion", pid, {**p.model_dump(mode="json"), "id": pid, "by": user})

    def adjustments(self, tenant: str) -> Dict[str, Dict[str, Any]]:
        return (self.store.find(tenant, "setting", "forecast_adjust") or {}).get("skus", {})

    def adjust(self, tenant: str, sku: str, pct: float, user: str, note: Optional[str] = None) -> Dict[str, Any]:
        if not -0.95 <= pct <= 5:
            raise ValueError("adjustment must be between -95% and +500%")
        self.store.get(tenant, "item", sku)
        doc = self.store.find(tenant, "setting", "forecast_adjust") or {"skus": {}}
        if pct == 0:
            doc["skus"].pop(sku, None)
        else:
            doc["skus"][sku] = {"pct": pct, "by": user, "note": note, "at": now_iso()}
        self.store.put(tenant, "setting", "forecast_adjust", doc)
        return doc["skus"].get(sku) or {"pct": 0}

    # ------------------------------------------------------------------ forecast
    def _promo_factor(self, promos: List[Dict[str, Any]], item: Dict[str, Any], wk: date, shares: Dict[str, float]) -> Tuple[float, List[str]]:
        factor, names = 1.0, []
        for p in promos:
            if item["sku"] not in p["skus"] and not (p.get("category") and p["category"] == item.get("category")):
                continue
            start, end = date.fromisoformat(p["start"]), date.fromisoformat(p["end"])
            overlap = (min(end, wk + timedelta(days=6)) - max(start, wk)).days + 1
            if overlap <= 0:
                continue
            reach = sum(shares.get(c, 0.0) for c in p["connection_ids"]) if p["connection_ids"] and shares else 1.0
            factor *= 1 + p["uplift_pct"] * (overlap / 7) * reach
            names.append(p["name"])
        return factor, names

    def forecast(self, tenant: str, today: Optional[date] = None, horizon: int = HORIZON_WEEKS) -> Dict[str, Any]:
        today = today or datetime.now(timezone.utc).date()
        weeks, series, shares = self.weekly_history(tenant, today)
        items = {i["sku"]: i for i in self.store.list(tenant, "item")}
        promos, adjust = self.promotions(tenant), self.adjustments(tenant)
        future = [week_start(today) + timedelta(weeks=k) for k in range(horizon)]
        base: Dict[str, Dict[str, Any]] = {}
        for sku, item in items.items():
            y = series.get(sku, [0.0] * len(weeks))
            first = next((k for k, v in enumerate(y) if v > 0), None)
            y = y[first:] if first is not None else []
            if len(y) >= 4:
                method, fc, err, scores = best_fit(y, horizon)
                base[sku] = {"method": method, "base": fc, "wape": err, "scores": scores, "history_weeks": len(y)}
            else:
                base[sku] = {"method": None, "base": [0.0] * horizon, "wape": None, "scores": {}, "history_weeks": len(y)}
        rows = []
        for sku, item in sorted(items.items()):
            b = base[sku]
            note = None
            like = (item.get("attributes") or {}).get("like_sku")
            if b["method"] is None and like and like in base and base[like]["method"]:
                factor = float((item.get("attributes") or {}).get("like_factor") or 1.0)
                b = {**b, "method": f"like {like}", "base": [round(v * factor, 2) for v in base[like]["base"]]}
                note = f"new product: forecast of {like} × {factor:g}"
            elif b["method"] is None:
                note = "not enough history (needs 4 weeks or a similar item in attribute like_sku)"
            adj = adjust.get(sku, {}).get("pct", 0.0)
            weekly, promo_weeks = [], []
            for wk, v in zip(future, b["base"]):
                f, names = self._promo_factor(promos, item, wk, shares.get(sku, {}))
                weekly.append(round(v * f * (1 + adj), 2))
                promo_weeks.append(names)
            hist = series.get(sku, [0.0] * len(weeks))
            rows.append({"sku": sku, "name": item["name"], "category": item.get("category"), "method": b["method"],
                         "wape": b["wape"], "scores": b["scores"], "history_weeks": b["history_weeks"], "note": note,
                         "adjustment": adjust.get(sku), "kit": bool(item.get("components")),
                         "history": [round(v, 2) for v in hist[-26:]], "forecast": weekly, "promotions": promo_weeks,
                         "last_4w": round(sum(hist[-4:]), 1), "next_4w": round(sum(weekly[:4]), 1), "next_13w": round(sum(weekly), 1),
                         "channel_shares": {k: round(v, 3) for k, v in shares.get(sku, {}).items()}})
        return {"weeks": [w.isoformat() for w in weeks[-26:]], "future": [w.isoformat() for w in future], "rows": rows,
                "accuracy": _portfolio_wape(rows)}

    def component_weekly(self, tenant: str, weeks: int, today: Optional[date] = None) -> Dict[str, List[float]]:
        """Weekly forecast per stocked SKU, kit forecasts expanded into their components."""
        fc = self.forecast(tenant, today, horizon=min(max(weeks, 1), 60))
        items = {i["sku"]: i for i in self.store.list(tenant, "item")}
        out: Dict[str, List[float]] = defaultdict(lambda: [0.0] * len(fc["future"]))
        for r in fc["rows"]:
            if r["method"] is None:
                continue  # no usable forecast: purchasing falls back to past sales for this SKU
            for comp in (items[r["sku"]].get("components") or [{"sku": r["sku"], "quantity": 1}]):
                acc = out[comp["sku"]]
                for k, v in enumerate(r["forecast"]):
                    acc[k] += v * float(comp["quantity"])
        return dict(out)


def units_over(weekly: List[float], days: int) -> float:
    """Units in the next `days` from a weekly forecast (part weeks pro rata; beyond the horizon: last week repeats)."""
    if not weekly:
        return 0.0
    full, part = divmod(int(days), 7)
    ext = weekly + [weekly[-1]] * max(0, full + 1 - len(weekly))
    return sum(ext[:full]) + ext[full] * part / 7


def _portfolio_wape(rows: List[Dict[str, Any]]) -> Optional[float]:
    scored = [r for r in rows if r["wape"] is not None]
    if not scored:
        return None
    weights = [sum(r["history"][-6:]) for r in scored]
    total = sum(weights)
    return round(sum(r["wape"] * w for r, w in zip(scored, weights)) / total, 3) if total else None
