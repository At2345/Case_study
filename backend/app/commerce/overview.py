"""Overview per Trading Hub product: key figures, to-dos, recent activity and getting-started steps.

Each overview answers "what needs me now?" with links into the product's pages (/<product>/<page>).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List

from app.commerce.purchasing import OPEN_PO


def _dt(v: str) -> datetime:
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def kpi(label: str, value: Any, hint: str = "", tone: str = "") -> Dict[str, Any]:
    return {"label": label, "value": value, "hint": hint, "tone": tone}


def todo(label: str, count: int, link: str, tone: str = "amber") -> Dict[str, Any]:
    return {"label": label, "count": count, "link": link, "tone": tone}


def step(label: str, done: bool, link: str) -> Dict[str, Any]:
    return {"label": label, "done": bool(done), "link": link}


def money(v: float) -> str:
    return f"{v:,.0f} EUR"


class Overview:
    PRODUCTS = ("channels", "erp", "purchasing", "orders", "pricing", "catalogue", "crm", "returns", "profit")

    def __init__(self, commerce: Any, hub: Any) -> None:
        self.c, self.hub = commerce, hub

    def get(self, tenant: str, product: str) -> Dict[str, Any]:
        fn: Callable[[str], Dict[str, Any]] = getattr(self, f"_{product}", None)
        if product not in self.PRODUCTS or fn is None:
            raise KeyError(f"no overview for {product}")
        out = {"product": product, "kpis": [], "todos": [], "activity": [], "steps": [], **fn(tenant)}
        out["todos"] = [t for t in out["todos"] if t["count"]]
        out["empty"] = not self.hub.store.list_connections(tenant) and not self.c.store.list(tenant, "item", limit=1)
        return out

    # ------------------------------------------------------------------ products
    def _channels(self, tenant: str) -> Dict[str, Any]:
        conns = self.hub.store.list_connections(tenant)
        since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        week = self.hub.store.orders_between(tenant, since=since)
        failing = [c for c in conns if c.get("last_error")]
        return {
            "kpis": [kpi("Connections", len(conns)), kpi("Enabled", sum(c["enabled"] for c in conns)),
                     kpi("Orders, last 7 days", len(week)), kpi("With errors", len(failing), tone="rose" if failing else "")],
            "todos": [todo(f"{c['name']}: {c['last_error'][:80]}", 1, "/channels/connections", "rose") for c in failing[:5]],
            "activity": [{"at": e["at"], "text": f"{e['type'].replace('_', ' ')}", "link": "/channels/connections"}
                         for e in self.hub.store.events(tenant, limit=8)],
            "steps": [step("Connect a sales channel (or load the demo workspace)", conns, "/channels/connections"),
                      step("Run the first sync", any(c.get("last_sync_at") for c in conns), "/channels/connections"),
                      step("Add an automation for stock or orders", False, "/automate/playbooks")],
        }

    def _erp(self, tenant: str) -> Dict[str, Any]:
        items = self.c.store.list(tenant, "item")
        suppliers = self.c.store.list(tenant, "supplier")
        ledger = self.c.inventory.has_ledger(tenant)
        if ledger:
            levels = self.c.inventory.levels(tenant)
            value, negative, out_of_stock = levels["totals"]["value"], levels["totals"]["negative"], levels["totals"]["out_of_stock"]
        else:
            stock = self.c.purchasing._on_hand(tenant, self.c.purchasing.settings(tenant)["stock_mode"])
            value = sum(stock.get(i["sku"], 0) * (i.get("cost") or 0) for i in items)
            negative = out_of_stock = 0
        pos = self.c.store.list(tenant, "purchase_order")
        awaiting = [p for p in pos if p["status"] in OPEN_PO]
        no_cost = sum(1 for i in items if i.get("cost") is None)
        no_supplier = sum(1 for i in items if not i.get("supplier_id"))
        receipts = self.c.store.list(tenant, "receipt", limit=8)
        return {
            "kpis": [kpi("Items", len(items)), kpi("Suppliers", len(suppliers)),
                     kpi("Stock value at cost", money(value), "warehouse stock × landed cost" if ledger else "channel stock × landed cost"),
                     kpi("POs awaiting goods", len(awaiting))],
            "todos": [todo("SKUs out of stock", out_of_stock, "/erp/stock", "rose"),
                      todo("Stock positions below zero (count them)", negative, "/erp/stock", "rose"),
                      todo("Items without landed cost", no_cost, "/erp/items"),
                      todo("Items without supplier", no_supplier, "/erp/items"),
                      todo("Purchase orders to receive", len(awaiting), "/purchasing/orders", "sky")],
            "activity": [{"at": r["created_at"], "text": f"Received {r['quantity']:g} × {r['sku']} ({r.get('po_number', '')})",
                          "link": "/erp/receipts"} for r in receipts],
            "steps": [step("Import items from your channels", items, "/erp/items"),
                      step("Add suppliers with lead times", suppliers, "/erp/suppliers"),
                      step("Give every item a landed cost", items and not no_cost, "/erp/items"),
                      step("Link items to suppliers", items and not no_supplier, "/erp/items"),
                      step("Start the stock ledger (opening balance per warehouse)", ledger, "/erp/stock")],
        }

    def _purchasing(self, tenant: str) -> Dict[str, Any]:
        rows = self.c.purchasing.suggestions(tenant)["suggestions"]
        due = [r for r in rows if r["suggested_quantity"] > 0]
        urgent = [r for r in rows if r["urgent"]]
        pos = self.c.store.list(tenant, "purchase_order")
        suppliers = {s["id"]: s for s in self.c.store.list(tenant, "supplier")}
        now = datetime.now(timezone.utc)
        overdue = [p for p in pos if p["status"] in OPEN_PO and p.get("sent_at") and p["supplier_id"] in suppliers
                   and _dt(p["sent_at"]) + timedelta(days=suppliers[p["supplier_id"]]["lead_time_days"]) < now]
        drafts = [p for p in pos if p["status"] == "draft"]
        events = sorted(((e["at"], e, p) for p in pos for e in p.get("timeline", [])), key=lambda x: x[0], reverse=True)[:8]
        return {
            "kpis": [kpi("SKUs to reorder", len(due)), kpi("Urgent (cover < lead time)", len(urgent), tone="rose" if urgent else ""),
                     kpi("Open PO value", money(sum(p["total"] for p in pos if p["status"] in OPEN_PO))), kpi("Drafts", len(drafts))],
            "todos": [todo("Urgent SKUs: stock runs out before goods can arrive", len(urgent), "/purchasing/reorder", "rose"),
                      todo("Draft purchase orders to review and send", len(drafts), "/purchasing/orders"),
                      todo("Purchase orders past their lead time", len(overdue), "/purchasing/orders", "rose")],
            "activity": [{"at": at, "text": f"{p['number']} {e['event']} ({p['supplier_name']})", "link": "/purchasing/orders"}
                         for at, e, p in events],
            "steps": [step("Add suppliers with lead times", suppliers, "/erp/suppliers"),
                      step("Link items to suppliers", any(r["supplier_id"] for r in rows), "/erp/items"),
                      step("Create the first purchase order", pos, "/purchasing/reorder")],
        }

    def _orders(self, tenant: str) -> Dict[str, Any]:
        inbox = self.c.orders.inbox(tenant, days=30)
        now = datetime.now(timezone.utc)
        new = [o for o in inbox if o["status"] == "new"]
        stale = [o for o in new if o["created_at"] and now - _dt(o["created_at"]) > timedelta(hours=24)]
        routed = [o for o in inbox if o["status"] == "routed"]
        fulfilments = {f["id"]: f for f in self.c.store.list(tenant, "fulfilment")}
        hours = [(_dt(fulfilments[o["key"]]["shipped_at"]) - _dt(o["created_at"])).total_seconds() / 3600
                 for o in inbox if o["status"] == "shipped" and o["created_at"] and fulfilments.get(o["key"], {}).get("shipped_at")]
        late_routed = [o for o in routed if now - _dt(fulfilments[o["key"]]["routed_at"]) > timedelta(hours=48)] if routed else []
        warehouses = self.c.store.list(tenant, "warehouse")
        routing = self.c.orders.routing(tenant)
        return {
            "kpis": [kpi("New", len(new)), kpi("Routed, not shipped", len(routed)),
                     kpi("Shipped, last 30 days", sum(1 for o in inbox if o["status"] == "shipped")),
                     kpi("Order to ship", f"{sum(hours) / len(hours):.0f} h" if hours else "—", "average, last 30 days")],
            "todos": [todo("Orders on hold", sum(1 for o in inbox if o["status"] == "on_hold"), "/orders/inbox", "rose"),
                      todo("New orders older than 24 hours", len(stale), "/orders/inbox", "rose"),
                      todo("New orders to route", len(new), "/orders/inbox", "sky"),
                      todo("Routed more than 48 hours ago and not shipped", len(late_routed), "/orders/inbox", "rose")],
            "activity": [{"at": o["created_at"], "text": f"Order {o['external_id']} · {o['total']} {o['currency']} · {o['country']}",
                          "link": "/orders/inbox"} for o in inbox[:8]],
            "steps": [step("Add a warehouse (own or 3PL)", warehouses, "/orders/routing"),
                      step("Set routing rules or a default warehouse", routing.get("rules") or routing.get("default_warehouse_id"), "/orders/routing"),
                      step("Route and ship the first order", fulfilments, "/orders/inbox"),
                      step("Add an order rule (hold, tag or route)", self.c.store.list(tenant, "order_rule", limit=1), "/orders/rules")],
        }

    def _pricing(self, tenant: str) -> Dict[str, Any]:
        props = self.c.pricing.proposals(tenant)
        changes = [p for p in props if p["status"] == "change"]
        skipped = [p for p in props if p["status"] == "skipped"]
        floor = [p for p in props if p.get("raised_to_floor")]
        flagged = [s for s in self.c.pricing.consistency(tenant) if s["flag"]]
        rules = self.c.pricing.rules(tenant)
        return {
            "kpis": [kpi("Price rules", len(rules)), kpi("Changes to publish", len(changes)),
                     kpi("Held at margin floor", len(floor)), kpi("Inconsistent across channels", len(flagged))],
            "todos": [todo("Proposed price changes to review", len(changes), "/pricing/rules", "sky"),
                      todo("Listings skipped (no landed cost)", len(skipped), "/erp/items"),
                      todo("SKUs priced more than 10% apart across channels", len(flagged), "/pricing/consistency")],
            "steps": [step("Give items a landed cost", props and not skipped, "/erp/items"),
                      step("Create a price rule", rules, "/pricing/rules"),
                      step("Publish prices", self.c.store.list(tenant, "price_state", limit=1), "/pricing/rules")],
        }

    def _catalogue(self, tenant: str) -> Dict[str, Any]:
        rows = self.c.catalogue.products(tenant)
        listings = [ch for r in rows for ch in r["channels"]]
        not_ready = [ch for ch in listings if not ch["ready"]]
        avg = sum(r["completeness"] for r in rows) / len(rows) if rows else 0
        count = lambda word: sum(1 for r in rows if any(word in i for i in r["issues"]))  # noqa: E731
        return {
            "kpis": [kpi("Products", len(rows)), kpi("Average completeness", f"{avg:.0%}"),
                     kpi("Listings ready", f"{len(listings) - len(not_ready)} / {len(listings)}"), kpi("Missing GTIN", count("GTIN"))],
            "todos": [todo("Listings missing required data", len(not_ready), "/catalogue/products"),
                      todo("Products without a good description", count("description"), "/catalogue/products", "sky"),
                      todo("Products without an image", count("image"), "/catalogue/products")],
            "steps": [step("Import items", rows, "/erp/items"),
                      step("Reach 100% on one product", any(r["completeness"] == 1 for r in rows), "/catalogue/products"),
                      step("Draft descriptions with the local AI", False, "/catalogue/products")],
        }

    def _crm(self, tenant: str) -> Dict[str, Any]:
        customers = self.c.insights.scored(tenant)
        repeat = [x for x in customers if x.get("orders", 0) > 1]
        cases = self.c.support.cases(tenant)
        open_ = [k for k in cases if k["status"] == "open"]
        valuable_at_risk = [x for x in customers if x["churn_risk"] == "high" and x["segment"] in ("Can't lose them", "At risk", "Loyal", "Champions")]
        breached = [k for k in cases if (k.get("sla") or {}).get("first_response_breached")]
        return {
            "kpis": [kpi("Customers", len(customers)), kpi("Repeat customers", f"{len(repeat) / len(customers):.0%}" if customers else "—"),
                     kpi("Expected value, next 12 months", money(sum(x["clv_12m"] for x in customers))),
                     kpi("Open cases", len(open_), tone="amber" if open_ else "")],
            "todos": [todo("Cases past the first-response target", len(breached), "/crm/service", "rose"),
                      todo("Open service cases", len(open_), "/crm/service", "sky"),
                      todo("Valuable customers at high churn risk", len(valuable_at_risk), "/crm/segments", "rose")],
            "activity": [{"at": k["updated_at"], "text": f"Case: {k['subject']} ({k['status']})", "link": "/crm/service"} for k in cases[:8]],
            "steps": [step("Sync orders with customer data from a channel", customers, "/channels/connections"),
                      step("Open the service inbox", cases, "/crm/service")],
        }

    def _returns(self, tenant: str) -> Dict[str, Any]:
        summary = self.c.returns.summary(tenant, 30)
        rows = self.c.returns.list(tenant)
        received = [r for r in rows if r["status"] == "received"]
        graded = [r for r in rows if r["status"] == "graded"]
        sold = sum(s["sold"] for s in summary["skus"])
        returned = sum(s["returned"] for s in summary["skus"])
        top = max(summary["reasons"].items(), key=lambda kv: kv[1])[0].replace("_", " ") if summary["reasons"] else "—"
        return {
            "kpis": [kpi("Returns, last 30 days", summary["count"]),
                     kpi("Return rate (returned SKUs)", f"{returned / sold:.1%}" if sold else "—"),
                     kpi("Top reason", top), kpi("Waiting", len(received) + len(graded))],
            "todos": [todo("Portal returns on their way (mark received when they arrive)",
                           sum(1 for r in rows if r["status"] == "requested"), "/returns/register", "sky"),
                      todo("Returns to grade", len(received), "/returns/register"),
                      todo("Graded returns to close", len(graded), "/returns/register", "sky")],
            "activity": [{"at": r["updated_at"], "text": f"{r['sku']} × {r['quantity']}: {r['status']}", "link": "/returns/register"}
                         for r in rows[:8]],
            "steps": [step("Register the first return", rows, "/returns/register"),
                      step("Switch on the customer return portal", (self.c.store.find(tenant, "setting", "return_policy") or {}).get("enabled"),
                           "/returns/portal")],
        }

    def _profit(self, tenant: str) -> Dict[str, Any]:
        m = self.c.profit.margins(tenant, 30, "sku")
        t = m["totals"]
        losing = [r for r in m["rows"] if r["contribution"] < 0]
        missing = [r for r in m["rows"] if r["missing_cost_units"]]
        return {
            "kpis": [kpi("Revenue, 30 days", money(t["revenue"])), kpi("Contribution", money(t["contribution"])),
                     kpi("Margin", f"{t['margin_pct']:.1%}" if t["margin_pct"] is not None else "—"),
                     kpi("Loss-making SKUs", len(losing), tone="rose" if losing else "")],
            "todos": [todo("SKUs losing money after fees and refunds", len(losing), "/profit/margins", "rose"),
                      todo("SKUs sold without a landed cost", len(missing), "/erp/items")],
            "steps": [step("Set landed costs", m["rows"] and not missing, "/erp/items"),
                      step("Check channel fees", self.c.store.find(tenant, "setting", "fees"), "/pricing/rules")],
        }
