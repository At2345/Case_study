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

STATUSES = ("new", "on_hold", "routed", "shipped", "cancelled")
BATCH_ACTIONS = ("route", "ship", "cancel", "release")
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
    split_by_stock: bool = False  # with a stock ledger: ship lines from the warehouses that have them


class OrderRule(BaseModel):
    """Checked before routing, lowest priority first: conditions (all must hold) -> actions."""
    model_config = ConfigDict(extra="forbid")
    id: Optional[str] = Field(None, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    priority: int = Field(100, ge=0, le=100_000)
    enabled: bool = True
    countries: List[str] = Field(default_factory=list, max_length=60)
    connection_ids: List[str] = Field(default_factory=list, max_length=50)
    sku_prefix: Optional[str] = Field(None, max_length=40)
    min_total: Optional[float] = Field(None, ge=0)
    max_total: Optional[float] = Field(None, ge=0)
    min_units: Optional[int] = Field(None, ge=1)
    hold_reason: Optional[str] = Field(None, max_length=200)
    tags: List[str] = Field(default_factory=list, max_length=10)
    warehouse_id: Optional[str] = Field(None, max_length=32)
    stop: bool = False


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

    # ------------------------------------------------------------------ order rules
    def rules(self, tenant: str) -> List[Dict[str, Any]]:
        return sorted(self.store.list(tenant, "order_rule"), key=lambda r: (r["priority"], r["name"].lower()))

    def save_rule(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        rule = OrderRule.model_validate(data)
        if rule.warehouse_id and not self.store.find(tenant, "warehouse", rule.warehouse_id):
            raise ValueError(f"warehouse {rule.warehouse_id} not found")
        if not (rule.hold_reason or rule.tags or rule.warehouse_id):
            raise ValueError("a rule needs an action: hold, tag or route to a warehouse")
        rid = rule.id or new_id()
        return self.store.put(tenant, "order_rule", rid, {**rule.model_dump(), "id": rid})

    def evaluate(self, tenant: str, order: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {"hold": None, "tags": [], "warehouse_id": None, "matched": []}
        skus = [line.get("sku") or "" for line in order.get("lines", [])]
        units = sum(float(line.get("quantity") or 0) for line in order.get("lines", []))
        total = float(order.get("total") or 0)
        for r in self.rules(tenant):
            if not r["enabled"]:
                continue
            if r["countries"] and (order.get("country") or "").upper() not in [c.upper() for c in r["countries"]]:
                continue
            if r["connection_ids"] and order.get("connection_id") not in r["connection_ids"]:
                continue
            if r["sku_prefix"] and not any(s.startswith(r["sku_prefix"]) for s in skus):
                continue
            if r["min_total"] is not None and total < r["min_total"]:
                continue
            if r["max_total"] is not None and total > r["max_total"]:
                continue
            if r["min_units"] is not None and units < r["min_units"]:
                continue
            out["matched"].append(r["name"])
            out["tags"] += [t for t in r["tags"] if t not in out["tags"]]
            if r["hold_reason"] and not out["hold"]:
                out["hold"] = f"{r['hold_reason']} (rule: {r['name']})"
            if r["warehouse_id"] and not out["warehouse_id"]:
                out["warehouse_id"] = r["warehouse_id"]
            if r["stop"]:
                break
        return out

    def _allocate(self, tenant: str, order: Dict[str, Any], wid: str) -> List[Dict[str, Any]]:
        """One shipment from `wid` when it can, else the single warehouse that has everything, else split by line."""
        lines = [ln for ln in order["lines"] if ln.get("sku")]
        if not (self.routing(tenant)["split_by_stock"] and self.inventory is not None and self.inventory.has_ledger(tenant)):
            return [{"warehouse_id": wid, "lines": lines}]
        hand, res = self.inventory.on_hand(tenant), self.inventory.reserved(tenant)
        whs = [w["id"] for w in self.warehouses(tenant)]

        def free(sku: str, w: str) -> float:
            return hand.get((sku, w), 0.0) - res.get((sku, w), 0.0)

        def fits(w: str, ln: Dict[str, Any]) -> bool:
            return all(free(c, w) >= float(ln["quantity"]) * per for c, per in self.inventory.components(tenant, ln["sku"]))

        for w in [wid] + [x for x in whs if x != wid]:
            if all(fits(w, ln) for ln in lines):
                return [{"warehouse_id": w, "lines": lines}]
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for ln in lines:
            w = next((x for x in [wid] + whs if fits(x, ln)), wid)  # nobody has it: stays with the routed warehouse
            groups.setdefault(w, []).append(ln)
        return [{"warehouse_id": w, "lines": g} for w, g in groups.items()]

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
                         "warehouse_id": f.get("warehouse_id"), "carrier": f.get("carrier"), "tracking": f.get("tracking"),
                         "tags": f.get("tags", []), "hold_reason": f.get("hold_reason"),
                         "shipments": len(f.get("shipments") or []) or (1 if f.get("warehouse_id") else 0)})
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

    def route(self, tenant: str, key: str, user: str, warehouse_id: Optional[str] = None, skip_hold: bool = False) -> Dict[str, Any]:
        order = self._order(tenant, key)
        with self.store.lock:
            f = self._fulfilment(tenant, key)
            if f["status"] in ("shipped", "cancelled"):
                raise ValueError(f"order is already {f['status']}")
            if f["status"] == "on_hold" and not skip_hold:
                raise ValueError(f"order is on hold: {f.get('hold_reason')}; release it first")
            ev = self.evaluate(tenant, order)
            f["tags"] = sorted(set(f.get("tags", [])) | set(ev["tags"]))
            if ev["hold"] and not skip_hold and not warehouse_id:
                f.update(status="on_hold", hold_reason=ev["hold"])
                f["events"].append({"at": now_iso(), "event": "held", "by": user, "detail": ev["hold"]})
                return self.store.put(tenant, "fulfilment", key, f)
            wid = warehouse_id or ev["warehouse_id"] or self.choose_warehouse(tenant, order, order["connection_id"])
            if not wid:
                raise ValueError("no warehouse matches this order; add a routing rule or a default warehouse")
            self.store.get(tenant, "warehouse", wid)
            if warehouse_id:
                shipments = [{"warehouse_id": wid, "lines": [ln for ln in order["lines"] if ln.get("sku")]}]
            else:
                shipments = self._allocate(tenant, order, wid)
            booked = []
            for s in shipments:
                wh = self.store.get(tenant, "warehouse", s["warehouse_id"])
                if wh.get("webhook_url"):
                    from app.workflows import webhooks
                    body = {"order": {**order, "lines": s["lines"]}, "warehouse": {"id": wh["id"], "name": wh["name"]}}
                    suffix = "" if len(shipments) == 1 else f":{wh['id']}"
                    booked.append(webhooks.post_json(wh["webhook_url"], body, idempotency_key=f"fulfil:{key}{suffix}"))
            f.update(status="routed", warehouse_id=shipments[0]["warehouse_id"], routed_at=now_iso(),
                     booked=booked[0] if len(booked) == 1 else (booked or None), hold_reason=None,
                     shipments=shipments if len(shipments) > 1 else None)
            f["events"].append({"at": now_iso(), "event": "routed", "by": user, "warehouse_id": f["warehouse_id"],
                                "detail": f"split into {len(shipments)} shipments" if len(shipments) > 1 else None})
            return self.store.put(tenant, "fulfilment", key, f)

    def release(self, tenant: str, key: str, user: str) -> Dict[str, Any]:
        """Release a held order and route it (rules that hold are skipped this time)."""
        with self.store.lock:
            f = self._fulfilment(tenant, key)
            if f["status"] != "on_hold":
                raise ValueError("order is not on hold")
            f["events"].append({"at": now_iso(), "event": "released", "by": user, "detail": f.get("hold_reason")})
            self.store.put(tenant, "fulfilment", key, f)
        return self.route(tenant, key, user, skip_hold=True)

    def batch(self, tenant: str, keys: List[str], action: str, user: str, carrier: Optional[str] = None) -> Dict[str, Any]:
        if action not in BATCH_ACTIONS:
            raise ValueError(f"action must be one of {list(BATCH_ACTIONS)}")
        done, errors = [], []
        for key in keys:
            try:
                if action == "route":
                    self.route(tenant, key, user)
                elif action == "ship":
                    self.ship(tenant, key, user, carrier)
                elif action == "cancel":
                    self.cancel(tenant, key, user)
                else:
                    self.release(tenant, key, user)
                done.append(key)
            except (KeyError, ValueError, RuntimeError) as exc:
                errors.append({"key": key, "error": str(exc.args[0]) if exc.args else str(exc)})
        return {"done": done, "errors": errors}

    # ------------------------------------------------------------------ pick and pack
    def picklist(self, tenant: str, warehouse_id: str) -> Dict[str, Any]:
        """Everything routed to a warehouse and not shipped yet: totals per SKU in bin order, and the orders."""
        wh = self.store.get(tenant, "warehouse", warehouse_id)
        items = {i["sku"]: i for i in self.store.list(tenant, "item")}
        fulfilments = {f["id"]: f for f in self.store.list(tenant, "fulfilment", lambda d: d.get("status") == "routed")}
        totals: Dict[str, Dict[str, Any]] = {}
        orders = []
        for o in self.inbox(tenant, "routed", days=365):
            f = fulfilments.get(o["key"]) or {}
            shipments = f.get("shipments") or [{"warehouse_id": f.get("warehouse_id"), "lines": o["lines"]}]
            mine = [ln for s in shipments if s["warehouse_id"] == warehouse_id for ln in s["lines"] if ln.get("sku")]
            if not mine:
                continue
            orders.append({"key": o["key"], "external_id": o["external_id"], "customer_name": o.get("customer_name"),
                           "country": o.get("country"), "created_at": o.get("created_at"), "lines": mine, "tags": o.get("tags", [])})
            for ln in mine:
                comps = (items.get(ln["sku"]) or {}).get("components") or [{"sku": ln["sku"], "quantity": 1}]
                for c in comps:  # kits are picked as their components
                    item = items.get(c["sku"]) or {}
                    t = totals.setdefault(c["sku"], {"sku": c["sku"], "name": item.get("name"),
                                                     "bin": (item.get("attributes") or {}).get("bin"), "quantity": 0.0, "orders": 0})
                    t["quantity"] += float(ln["quantity"]) * float(c["quantity"])
                    t["orders"] += 1
        lines = sorted(totals.values(), key=lambda t: (t["bin"] is None, t["bin"] or "", t["sku"]))
        orders.sort(key=lambda o: o["created_at"] or "")
        return {"warehouse": {"id": wh["id"], "name": wh["name"]}, "lines": lines, "orders": orders,
                "units": sum(t["quantity"] for t in lines)}

    def packing_slips(self, tenant: str, keys: List[str]) -> List[Dict[str, Any]]:
        items = {i["sku"]: i for i in self.store.list(tenant, "item")}
        names = {c["id"]: c["name"] for c in self.hub.store.list_connections(tenant)} if self.hub else {}
        warehouses = {w["id"]: w["name"] for w in self.warehouses(tenant)}
        slips = []
        for key in keys[:500]:
            o = self._order(tenant, key)
            f = self._fulfilment(tenant, key)
            slips.append({"key": key, "external_id": o["external_id"], "channel": names.get(o["connection_id"], o["connection_id"]),
                          "created_at": o.get("created_at"), "customer_name": (o.get("customer") or {}).get("name"),
                          "country": o.get("country"), "warehouse": warehouses.get(f.get("warehouse_id")), "status": f["status"],
                          "lines": [{"sku": ln["sku"], "name": (items.get(ln["sku"]) or {}).get("name") or ln["sku"],
                                     "quantity": ln.get("quantity"),
                                     "bin": ((items.get(ln["sku"]) or {}).get("attributes") or {}).get("bin")}
                                    for ln in o["lines"] if ln.get("sku")]})
        return slips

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
