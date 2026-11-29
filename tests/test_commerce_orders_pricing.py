"""Orders & Fulfilment (inbox, routing, webhook booking, auto-route) and Pricing (floors, proposals, apply)."""
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet

from app.channels.base import ConfigField, ConnectorType
from app.channels.hub import ChannelHub
from app.channels.store import ChannelStore
from app.channels.vault import Vault
from app.commerce.pricing import round_price
from app.commerce.service import Commerce
from app.workflows import webhooks
from tests.test_api import auth, env  # noqa: F401  (fixture reuse)
from tests.test_channels_hub import SHOPS, FakeConnector, shop

NOW = datetime.now(timezone.utc)


class PricedFake(FakeConnector):
    def set_price(self, sku, price, currency=None):
        if self.state.get("price_down"):
            from app.channels.base import ChannelError
            raise ChannelError("fake: price API down")
        self.state.setdefault("prices", {})[sku] = price
        return {}


def priced_type(name):
    return ConnectorType(name, name, "shop", [ConfigField("shop", "Shop"), ConfigField("token", "Token", secret=True)],
                         PricedFake, capabilities=("orders", "inventory", "inventory_write", "price_write"))


def recent(oid, minutes_ago, country="DE", sku="MAT", status="open", total=20.0):
    at = (NOW - timedelta(minutes=minutes_ago)).isoformat()
    return {"external_id": oid, "status": status, "created_at": at, "updated_at": at, "currency": "EUR", "total": total,
            "country": country, "lines": [{"sku": sku, "quantity": 1, "price": total}], "customer": {"id": "c", "name": "Ann"}}


@pytest.fixture
def world(tmp_path):
    SHOPS.clear()
    hub = ChannelHub(ChannelStore(tmp_path / "c.db"), Vault(Fernet.generate_key()),
                     {"amazon": priced_type("amazon"), "shopify": priced_type("shopify")})
    c = Commerce(tmp_path / "commerce.db", hub)
    amz = hub.add("acme", "amazon", "Amazon DE", {"shop": "amz", "token": "good"})
    sho = hub.add("acme", "shopify", "Own shop", {"shop": "own", "token": "good"})
    return c, hub, amz, sho


# ---------------------------------------------------------------- pricing
def test_round_price_never_lowers():
    assert round_price(12.10, "99") == 12.99 and round_price(12.99, "99") == 12.99 and round_price(13.0, "99") == 13.99
    assert round_price(12.96, "95") == 13.95 and round_price(12.4, "50") == 12.5 and round_price(12.01, "whole") == 13
    assert round_price(12.345, "none") == 12.35 or round_price(12.345, "none") == 12.34


def test_proposals_respect_fee_aware_floor(world):
    c, hub, amz, sho = world
    for conn, key in ((amz, "amz"), (sho, "own")):
        shop(key)["stock"] = {"MAT": 10, "MUG": 5, "NOCOST": 1}
        hub.sync("acme", conn["id"], NOW)
    c.erp.upsert_item("acme", {"sku": "MAT", "name": "Mat", "cost": 10, "price": 29.9})
    c.erp.upsert_item("acme", {"sku": "MUG", "name": "Mug", "cost": 4, "price": 9.9, "category": "kitchen"})
    c.erp.upsert_item("acme", {"sku": "NOCOST", "name": "No cost"})
    assert c.pricing.fees("acme") == {amz["id"]: 0.15, sho["id"]: 0.02}
    c.pricing.save_rule("acme", {"name": "Default", "priority": 100, "strategy": "cost_plus", "markup_pct": 1.0,
                                 "min_margin_pct": 0.2, "rounding": "99"})
    c.pricing.save_rule("acme", {"name": "Mugs fixed", "priority": 10, "category": "kitchen", "strategy": "fixed",
                                 "price": 4.0, "min_margin_pct": 0.25, "rounding": "99"})
    with pytest.raises(ValueError, match="needs a price"):
        c.pricing.save_rule("acme", {"name": "x", "strategy": "fixed"})

    props = {(p["channel"], p["sku"]): p for p in c.pricing.proposals("acme")}
    mat_amz = props[("Amazon DE", "MAT")]
    assert mat_amz["price"] == 23.99 and mat_amz["floor"] == round(10 * 1.2 / 0.85, 2)  # 10*2/0.85 = 23.53 -> .99
    assert props[("Own shop", "MAT")]["price"] == 20.99  # 20/0.98 = 20.41 -> 20.99
    mug = props[("Amazon DE", "MUG")]
    assert mug["raised_to_floor"] is True and mug["price"] == 5.99  # fixed 4.00 < floor 5.88
    assert props[("Amazon DE", "NOCOST")]["status"] == "skipped" and "landed cost" in props[("Amazon DE", "NOCOST")]["reason"]

    shop("own")["price_down"] = True
    result = c.pricing.apply("acme", "danny")
    assert len(result["applied"]) == 2 and {e["key"].split(":")[0] for e in result["errors"]} == {sho["id"]}
    assert shop("amz")["prices"] == {"MAT": 23.99, "MUG": 5.99}
    again = {(p["channel"], p["sku"]): p["status"] for p in c.pricing.proposals("acme")}
    assert again[("Amazon DE", "MAT")] == "unchanged" and again[("Own shop", "MAT")] == "change"

    shop("own")["price_down"] = False
    c.pricing.apply("acme", "danny", keys=[f"{sho['id']}:MAT"])
    flagged = {r["sku"]: r for r in c.pricing.consistency("acme")}
    assert flagged["MAT"]["prices"] == {amz["id"]: 23.99, sho["id"]: 20.99} and flagged["MAT"]["flag"] is True
    assert flagged["MUG"]["flag"] is False  # only one channel


def test_fee_overrides(world):
    c, hub, amz, sho = world
    assert c.pricing.save_fees("acme", {amz["id"]: 0.08})[amz["id"]] == 0.08
    with pytest.raises(ValueError):
        c.pricing.save_fees("acme", {amz["id"]: 0.95})
    with pytest.raises(KeyError):
        c.pricing.save_fees("acme", {"nope": 0.1})


# ---------------------------------------------------------------- orders
def test_inbox_routing_and_fulfilment(world, monkeypatch):
    c, hub, amz, sho = world
    booked = []
    monkeypatch.setattr(webhooks, "post_json", lambda url, body, idempotency_key, **k: booked.append((url, idempotency_key))
                        or {"status_code": 200, "response": {"booked": True}, "truncated": False})
    shop("amz")["orders"] = [recent("A1", 30, "FR"), recent("A2", 20, "DE", sku="BIG-SOFA"), recent("A3", 10, status="Canceled")]
    hub.sync("acme", amz["id"], NOW)
    inbox = {r["external_id"]: r for r in c.orders.inbox("acme")}
    assert inbox["A1"]["status"] == "new" and inbox["A3"]["status"] == "cancelled" and inbox["A1"]["customer_name"] == "Ann"

    own = c.orders.save_warehouse("acme", {"name": "Own DC", "country": "DE"})
    tpl = c.orders.save_warehouse("acme", {"name": "FR 3PL", "kind": "3pl", "webhook_url": "https://n8n.example.com/webhook/book"})
    bulky = c.orders.save_warehouse("acme", {"name": "Bulky goods"})
    with pytest.raises(ValueError, match="not found"):
        c.orders.save_routing("acme", {"rules": [{"warehouse_id": "nope"}]})
    c.orders.save_routing("acme", {"rules": [{"warehouse_id": bulky["id"], "sku_prefix": "BIG-"},
                                             {"warehouse_id": tpl["id"], "countries": ["fr"]}],
                                   "default_warehouse_id": own["id"]})
    r1 = c.orders.route("acme", f"{amz['id']}:A1", "danny")
    assert r1["warehouse_id"] == tpl["id"] and r1["booked"]["response"] == {"booked": True}
    assert booked == [("https://n8n.example.com/webhook/book", f"fulfil:{amz['id']}:A1")]
    assert c.orders.route("acme", f"{amz['id']}:A2", "danny")["warehouse_id"] == bulky["id"]  # first rule wins
    shipped = c.orders.ship("acme", f"{amz['id']}:A1", "3pl", "DHL", "JD0001")
    assert shipped["status"] == "shipped" and [e["event"] for e in shipped["events"]] == ["routed", "shipped"]
    with pytest.raises(ValueError, match="already shipped"):
        c.orders.route("acme", f"{amz['id']}:A1", "danny")
    with pytest.raises(ValueError, match="create a return"):
        c.orders.cancel("acme", f"{amz['id']}:A1", "danny")
    with pytest.raises(KeyError):
        c.orders.route("acme", f"{amz['id']}:NOPE", "danny")
    assert [r["external_id"] for r in c.orders.inbox("acme", "routed")] == ["A2"]


def test_auto_route_new_orders(world):
    c, hub, amz, sho = world
    own = c.orders.save_warehouse("acme", {"name": "Own DC"})
    c.orders.save_routing("acme", {"default_warehouse_id": own["id"], "auto_route": True})
    hub.sync("acme", amz["id"], NOW)  # first sync is silent
    shop("amz")["orders"] = [recent("N1", 1)]
    hub.sync("acme", amz["id"], NOW + timedelta(minutes=15))
    assert c.orders.inbox("acme")[0]["status"] == "routed"


def test_orders_pricing_api(env):  # noqa: F811
    client, _, _ = env
    SHOPS.clear()
    admin, planner, auditor = auth(client, "root"), auth(client), auth(client, "ada")
    hub = client.app.state.channel_hub
    hub.types["shopify"] = priced_type("shopify")
    conn = hub.add("default", "shopify", "Own shop", {"shop": "s", "token": "good"})
    shop("s")["orders"] = [recent("1", 5)]
    shop("s")["stock"] = {"MAT": 3}
    hub.sync("default", conn["id"], NOW)

    wh = client.post("/api/v1/commerce/warehouses", headers=planner, json={"name": "DC"}).json()
    assert client.put("/api/v1/commerce/routing", headers=planner, json={"default_warehouse_id": wh["id"]}).status_code == 403
    assert client.put("/api/v1/commerce/routing", headers=admin, json={"default_warehouse_id": wh["id"]}).status_code == 200
    key = f"{conn['id']}:1"
    assert client.post(f"/api/v1/commerce/orders/{key}/route", headers=auditor).status_code == 403
    assert client.post(f"/api/v1/commerce/orders/{key}/route", headers=planner).json()["status"] == "routed"
    assert client.post(f"/api/v1/commerce/orders/{key}/ship", headers=planner, json={"carrier": "DPD"}).json()["carrier"] == "DPD"
    assert client.get("/api/v1/commerce/orders?status=shipped", headers=auditor).json()["orders"][0]["external_id"] == "1"

    client.post("/api/v1/commerce/items", headers=planner, json={"sku": "MAT", "name": "Mat", "cost": 10})
    rule = client.post("/api/v1/commerce/pricing/rules", headers=planner, json={"name": "All", "markup_pct": 1}).json()
    props = client.get("/api/v1/commerce/pricing/proposals", headers=auditor).json()["proposals"]
    assert props[0]["price"] == 20.99 and props[0]["status"] == "change"
    assert client.post("/api/v1/commerce/pricing/apply", headers=planner, json={}).json()["applied"] == [f"{conn['id']}:MAT"]
    assert client.put("/api/v1/commerce/pricing/fees", headers=planner, json={conn["id"]: 0.1}).status_code == 403
    assert client.delete(f"/api/v1/commerce/pricing/rules/{rule['id']}", headers=planner).json() == {"deleted": rule["id"]}
    client.put("/api/v1/admin/hub/products/pricing", headers=admin, json={"enabled": False})
    assert client.get("/api/v1/commerce/pricing/proposals", headers=planner).status_code == 403
