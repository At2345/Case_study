"""Demo channel: a simulated shop or marketplace for trying the Trading Hub without accounts.

State lives in the connection's private folder (state.json). Each sync "sells" a few units for the time
that has passed since the last sync, so the hub looks alive. Writes (stock, prices) are kept in the state.
`profile` tells fee tables and listing checks which real channel it imitates.
"""
from __future__ import annotations

import json
from itertools import accumulate
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.channels.base import ConfigField, Connector, ConnectorType

PROFILES = ("amazon", "ebay", "mirakl", "shopify", "woocommerce")
MAX_SIM_DAYS = 400


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def weekly_factor(day: datetime) -> float:
    return (1.0, 0.95, 0.95, 1.0, 1.05, 1.15, 1.2)[day.weekday()]


def season_factor(day: datetime, peak_month: Optional[int]) -> float:
    base = 1.35 if day.month == 11 and day.day >= 20 else (1.25 if day.month == 12 and day.day <= 20 else 1.0)  # BFCM, Christmas
    if peak_month:
        distance = min(abs(day.month - peak_month), 12 - abs(day.month - peak_month))
        base *= 1 + 0.6 * math.cos(math.pi * min(distance, 3) / 3) if distance <= 3 else 0.7
    return base


class DemoConnector(Connector):
    type_name = "demo"

    def __init__(self, config: Dict[str, Any], client: Any = None) -> None:
        self.config = config
        self.path = Path(config["_data_dir"]) / "state.json"

    # ------------------------------------------------------------------ state
    def load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {"listings": {}, "orders": [], "customers": [], "generated_until": None, "seq": 1000}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, state: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        tmp.replace(self.path)

    # ------------------------------------------------------------------ simulation
    def simulate(self, state: Dict[str, Any], until: datetime) -> int:
        """Create orders from `generated_until` to `until` from each listing's daily rate. Returns orders added."""
        start = datetime.fromisoformat(state["generated_until"]) if state.get("generated_until") else until - timedelta(days=1)
        start = max(start, until - timedelta(days=MAX_SIM_DAYS))
        if until <= start or not state["listings"]:
            return 0
        rng = random.Random(f"{self.config.get('seed', 'demo')}:{start.isoformat()}")
        countries = state.get("countries") or ["DE"]
        cum = list(accumulate(state["customer_weights"])) if state.get("customers") and state.get("customer_weights") else None
        added = 0
        day = start
        while day < until:
            step_end = min(day + timedelta(days=1), until)
            share = (step_end - day).total_seconds() / 86400
            for sku, listing in state["listings"].items():
                if not listing.get("active", True):
                    continue
                expected = listing["rate"] * share * weekly_factor(day) * season_factor(day, listing.get("peak_month"))
                expected *= (listing["base_price"] / listing["price"]) ** 1.5 if listing.get("price") else 1  # price elasticity
                units = _poisson(rng, expected)
                stock = listing.get("stock", 0)
                units = min(units, int(stock)) if listing.get("stock_limited", True) else units
                for _ in range(units):
                    at = day + timedelta(seconds=rng.random() * (step_end - day).total_seconds())
                    customer = (rng.choices(state["customers"], cum_weights=cum)[0] if cum
                                else (rng.choice(state["customers"]) if state.get("customers") else None))
                    qty = 1 if rng.random() < 0.85 else 2
                    qty = min(qty, int(listing.get("stock", qty))) or 1
                    state["seq"] += 1
                    status = "Canceled" if rng.random() < 0.02 else "open"
                    state["orders"].append({
                        "external_id": f"{self.config.get('prefix', 'D')}{state['seq']}", "status": status,
                        "created_at": _iso(at), "updated_at": _iso(at), "currency": "EUR",
                        "total": round(qty * listing["price"], 2), "country": rng.choice(countries),
                        "lines": [{"sku": sku, "quantity": qty, "price": listing["price"]}],
                        **({"customer": customer} if customer else {})})
                    if status != "Canceled":
                        listing["stock"] = max(0, listing.get("stock", 0) - qty)
                    added += 1
            day = step_end
        state["generated_until"] = until.isoformat()
        if len(state["orders"]) > 20_000:
            state["orders"] = state["orders"][-20_000:]
        return added

    # ------------------------------------------------------------------ connector interface
    def test(self) -> Dict[str, Any]:
        return {"account": f"demo {self.config.get('profile', 'shop')}", "simulated": True}

    def fetch_orders(self, since: Optional[datetime]) -> List[Dict[str, Any]]:
        state = self.load()
        self.simulate(state, datetime.now(timezone.utc))
        self.save(state)
        cut = _iso(since) if since else ""
        return [o for o in state["orders"] if o["updated_at"] >= cut]

    def fetch_inventory(self) -> List[Dict[str, Any]]:
        return [{"sku": s, "quantity": float(v.get("stock", 0))} for s, v in self.load()["listings"].items()]

    def set_inventory(self, sku: str, quantity: int) -> Dict[str, Any]:
        state = self.load()
        state["listings"].setdefault(sku, {"rate": 0.0, "price": 0.0, "base_price": 0.0})["stock"] = int(quantity)
        self.save(state)
        return {"simulated": True}

    def competitive_prices(self, skus: List[str]) -> List[Dict[str, Any]]:
        state = self.load()
        out = []
        for sku in skus:
            listing = state["listings"].get(sku)
            if not listing or not listing.get("base_price"):
                continue
            rng = random.Random(f"{self.config.get('seed', 'demo')}:competitor:{sku}")
            name = "Buy Box" if self.config.get("profile") in ("amazon", "ebay", "mirakl") else "Price comparison"
            out.append({"sku": sku, "competitor": f"{name} (simulated)", "price": round(listing["base_price"] * rng.uniform(0.9, 1.06), 2),
                        "currency": "EUR", "ours": False})
        return out

    def set_price(self, sku: str, price: float, currency: Optional[str] = None) -> Dict[str, Any]:
        state = self.load()
        listing = state["listings"].setdefault(sku, {"rate": 0.0, "stock": 0, "base_price": float(price)})
        listing["price"] = round(float(price), 2)
        self.save(state)
        return {"simulated": True}


def _poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    if lam > 30:
        return max(0, int(round(rng.gauss(lam, math.sqrt(lam)))))
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


DEMO = ConnectorType(
    "demo", "Demo channel (simulated)", "shop",
    [ConfigField("profile", "Imitates", default="shopify", help="amazon, ebay, mirakl, shopify or woocommerce"),
     ConfigField("prefix", "Order number prefix", required=False, default="D"),
     ConfigField("seed", "Random seed", required=False, default="demo")],
    DemoConnector, capabilities=("orders", "inventory", "inventory_write", "price_write"),
    notes="Simulated sales for trying the hub; no external account, nothing leaves this computer.")


def effective_type(conn: Dict[str, Any]) -> str:
    """The real channel type a connection behaves like (demo channels imitate one)."""
    if conn.get("type") == "demo":
        return (conn.get("config") or {}).get("profile") or "shopify"
    return conn.get("type", "")
