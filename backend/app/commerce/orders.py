"""Orders & Fulfilment: one order inbox for every channel, routed to warehouses or 3PLs.

A warehouse can have a booking webhook (for example an n8n flow that books the order with a 3PL); the
call uses the same SSRF guard and idempotency key as playbook webhooks. Routing rules are checked in
order (country, channel, SKU prefix); the first match wins, otherwise the default warehouse.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.commerce.store import CommerceStore, new_id, now_iso

STATUSES = ("new", "routed", "shipped", "cancelled")
CANCELLED_CHANNEL_STATES = {"cancelled", "canceled", "refunded", "CANCELED", "Canceled"}


class Warehouse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Optional[str] = Field(None, max_length=32)
    name: str = Field(min_length=1, max_length=80)
    kind: str = Field("own", pattern="^(own|3pl)$")
    webhook_url: Optional[str] = Field(None, pattern=r"^https?://", max_length=2048)
    country: Optional[str] = Field(None, max_length=3)


class RoutingRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    warehouse_id: str = Field(max_length=32)
    countries: List[str] = Field(default_factory=list, max_length=60)
    connection_ids: List[str] = Field(default_factory=list, max_length=50)
    sku_prefix: Optional[str] = Field(None, max_length=40)


class Routing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules: List[RoutingRule] = Field(default_factory=list, max_length=100)
    default_warehouse_id: Optional[str] = Field(None, max_length=32)
    auto_route: bool = False


def order_key(connection_id: str, external_id: str) -> str:
    return f"{connection_id}:{external_id}"


class Orders:
    def __init__(self, store: CommerceStore, hub: Any) -> None:
        self.store, self.hub = store, hub
        self.inventory: Any = None  # set by Commerce: shipping books sale movements

    # ------------------------------------------------------------------ warehouses and routing
    def save_warehouse(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        wh = Warehouse.model_validate(data)
        wid = wh.id or new_id()
        return self.store.put(tenant, "warehouse", wid, {**wh.model_dump(), "id": wid})

    def warehouses(self, tenant: str) -> List[Dict[str, Any]]:
        return sorted(self.store.list(tenant, "warehouse"), key=lambda w: w["name"].lower())

    def routing(self, tenant: str) -> Dict[str, Any]:
        doc = self.store.find(tenant, "setting", "routing")
        return Routing.model_validate({k: v for k, v in (doc or {}).items() if k in Routing.model_fields}).model_dump()

    def save_routing(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        routing = Routing.model_validate(data)
        known = {w["id"] for w in self.warehouses(tenant)}
        for wid in [r.warehouse_id for r in routing.rules] + ([routing.default_warehouse_id] if routing.default_warehouse_id else []):
            if wid not in known:
                raise ValueError(f"warehouse {wid} not found")
        self.store.put(tenant, "setting", "routing", routing.model_dump())
        return self.routing(tenant)

    def choose_warehouse(self, tenant: str, order: Dict[str, Any], connection_id: str) -> Optional[str]:
        routing = self.routing(tenant)
        skus = [line.get("sku") or "" for line in order.get("lines", [])]
        for rule in routing["rules"]:
            if rule["countries"] and (order.get("country") or "").upper() not in [c.upper() for c in rule["countries"]]:
                continue
            if rule["connection_ids"] and connection_id not in rule["connection_ids"]:
                continue
            if rule["sku_prefix"] and not any(s.startswith(rule["sku_prefix"]) for s in skus):
                continue
            return rule["warehouse_id"]
        return routing["default_warehouse_id"]

    # ------------------------------------------------------------------ inbox
    def inbox(self, tenant: str, status: Optional[str] = None, days: int = 60) -> List[Dict[str, Any]]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        fulfilments = {f["id"]: f for f in self.store.list(tenant, "fulfilment")}
        rows = []
        for o in self.hub.store.orders_between(tenant, since=since):
            key = order_key(o["connection_id"], o["external_id"])
            f = fulfilments.get(key) or {}
            state = f.get("status") or ("cancelled" if o.get("status") in CANCELLED_CHANNEL_STATES else "new")
            if status and state != status:
                continue
            rows.append({"key": key, "connection_id": o["connection_id"], "external_id": o["external_id"],
                         "channel_status": o.get("status"), "created_at": o.get("created_at"), "country": o.get("country"),
                         "total": o.get("total"), "currency": o.get("currency"), "lines": o["lines"],
                         "customer_name": (o.get("customer") or {}).get("name"), "status": state,
                         "warehouse_id": f.get("warehouse_id"), "carrier": f.get("carrier"), "tracking": f.get("tracking")})
        rows.sort(key=lambda r: r["created_at"] or "", reverse=True)
        return rows

    def _order(self, tenant: str, key: str) -> Dict[str, Any]:
        cid, _, ext = key.partition(":")
        match = [o for o in self.hub.store.orders(tenant, cid, limit=100_000) if o["external_id"] == ext]
        if not match:
            raise KeyError(f"order {key} not found")
        return match[0]

    def _fulfilment(self, tenant: str, key: str) -> Dict[str, Any]:
        return self.store.find(tenant, "fulfilment", key) or {"status": "new", "events": []}

    def route(self, tenant: str, key: str, user: str, warehouse_id: Optional[str] = None) -> Dict[str, Any]:
        order = self._order(tenant, key)
        with self.store.lock:
            f = self._fulfilment(tenant, key)
            if f["status"] in ("shipped", "cancelled"):
                raise ValueError(f"order is already {f['status']}")
            wid = warehouse_id or self.choose_warehouse(tenant, order, order["connection_id"])
            if not wid:
                raise ValueError("no warehouse matches this order; add a routing rule or a default warehouse")
            wh = self.store.get(tenant, "warehouse", wid)
            booked = None
            if wh.get("webhook_url"):
                from app.workflows import webhooks
                booked = webhooks.post_json(wh["webhook_url"], {"order": order, "warehouse": {"id": wid, "name": wh["name"]}},
                                            idempotency_key=f"fulfil:{key}")
            f.update(status="routed", warehouse_id=wid, routed_at=now_iso(), booked=booked)
            f["events"].append({"at": now_iso(), "event": "routed", "by": user, "warehouse_id": wid})
            return self.store.put(tenant, "fulfilment", key, f)

    def ship(self, tenant: str, key: str, user: str, carrier: Optional[str] = None,
             tracking: Optional[str] = None) -> Dict[str, Any]:
        order = self._order(tenant, key)
        with self.store.lock:
            f = self._fulfilment(tenant, key)
            if f["status"] == "cancelled":
                raise ValueError("order is cancelled")
            if f["status"] == "on_hold":
                raise ValueError(f"order is on hold: {f.get('hold_reason') or 'release it first'}")
            first_time = f["status"] != "shipped"
            f.update(status="shipped", carrier=carrier, tracking=tracking, shipped_at=now_iso())
            if first_time and self.inventory is not None:
                shipments = f.get("shipments") or ([{"warehouse_id": f["warehouse_id"],
                                                     "lines": [ln for ln in order["lines"] if ln.get("sku")]}]
                                                   if f.get("warehouse_id") else [])
                self.inventory.on_shipped(tenant, key, shipments, user)
            f["events"].append({"at": now_iso(), "event": "shipped", "by": user, "carrier": carrier})
            return self.store.put(tenant, "fulfilment", key, f)

    def cancel(self, tenant: str, key: str, user: str) -> Dict[str, Any]:
        self._order(tenant, key)
        with self.store.lock:
            f = self._fulfilment(tenant, key)
            if f["status"] == "shipped":
                raise ValueError("a shipped order cannot be cancelled; create a return instead")
            f["status"] = "cancelled"
            f["events"].append({"at": now_iso(), "event": "cancelled", "by": user})
            return self.store.put(tenant, "fulfilment", key, f)

    def on_channel_event(self, tenant: str, cid: str, type_: str, payload: Dict[str, Any]) -> None:
        """Auto-route new orders when the tenant switched it on."""
        if type_ != "order_created" or not self.routing(tenant)["auto_route"]:
            return
        order = payload.get("order") or {}
        try:
            self.route(tenant, order_key(cid, str(order.get("external_id"))), "auto-route")
        except (KeyError, ValueError, RuntimeError):
            pass  # stays "new" for a person to handle
