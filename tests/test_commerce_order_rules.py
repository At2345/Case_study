"""Order rules (hold, tag, route), release, split by stock, batch actions, pick lists, packing slips."""
import pytest

from app.workflows import webhooks
from tests.test_api import auth, env  # noqa: F401  (fixture reuse)
from tests.test_channels_hub import SHOPS, shop
from tests.test_commerce_orders_pricing import NOW, priced_type, recent, world  # noqa: F401


def order(oid, minutes, lines, total=20.0, country="DE"):
    return {**recent(oid, minutes, country=country, total=total), "lines": lines}


def test_rules_hold_tag_route_and_release(world):
    c, hub, amz, sho = world
    own = c.orders.save_warehouse("acme", {"name": "Own DC"})
    bulky = c.orders.save_warehouse("acme", {"name": "Bulky"})
    c.orders.save_routing("acme", {"default_warehouse_id": own["id"]})
    with pytest.raises(ValueError, match="needs an action"):
        c.orders.save_rule("acme", {"name": "nothing"})
    with pytest.raises(ValueError, match="not found"):
        c.orders.save_rule("acme", {"name": "x", "warehouse_id": "nope"})
    c.orders.save_rule("acme", {"name": "Big", "priority": 1, "min_total": 100, "hold_reason": "check payment", "tags": ["review"]})
    c.orders.save_rule("acme", {"name": "Sofas", "priority": 2, "sku_prefix": "SOFA", "warehouse_id": bulky["id"], "tags": ["bulky"]})
    c.orders.save_rule("acme", {"name": "Off", "priority": 3, "enabled": False, "tags": ["never"]})
    shop("amz")["orders"] = [order("A1", 30, [{"sku": "SOFA-1", "quantity": 1, "price": 300}], total=300),
                             order("A2", 20, [{"sku": "SOFA-2", "quantity": 1, "price": 50}], total=50),
                             order("A3", 10, [{"sku": "MAT", "quantity": 1, "price": 20}])]
    hub.sync("acme", amz["id"], NOW)
    k1, k2, k3 = (f"{amz['id']}:A{i}" for i in (1, 2, 3))
    held = c.orders.route("acme", k1, "danny")
    assert held["status"] == "on_hold" and "check payment (rule: Big)" == held["hold_reason"] and held["tags"] == ["bulky", "review"]
    with pytest.raises(ValueError, match="on hold"):
        c.orders.route("acme", k1, "danny")
    with pytest.raises(ValueError, match="on hold"):
        c.orders.ship("acme", k1, "danny")
    assert c.orders.route("acme", k2, "danny")["warehouse_id"] == bulky["id"]  # rule routes before routing rules
    assert c.orders.route("acme", k3, "danny")["tags"] == []
    released = c.orders.release("acme", k1, "danny")
    assert released["status"] == "routed" and released["warehouse_id"] == bulky["id"] and released["hold_reason"] is None
    assert [e["event"] for e in released["events"]] == ["held", "released", "routed"]
    with pytest.raises(ValueError, match="not on hold"):
        c.orders.release("acme", k1, "danny")
    inbox = {o["external_id"]: o for o in c.orders.inbox("acme")}
    assert inbox["A1"]["tags"] == ["bulky", "review"] and inbox["A1"]["shipments"] == 1

    result = c.orders.batch("acme", [k1, k2, f"{amz['id']}:NOPE"], "ship", "danny", "DHL")
    assert result["done"] == [k1, k2] and result["errors"][0]["key"].endswith("NOPE")
    with pytest.raises(ValueError):
        c.orders.batch("acme", [k3], "explode", "danny")


def test_split_by_stock_picklist_and_slips(world, monkeypatch):
    c, hub, amz, sho = world
    booked = []
    monkeypatch.setattr(webhooks, "post_json", lambda url, body, idempotency_key, **k: booked.append((url, idempotency_key, body["order"]["lines"])) or {})
    own = c.orders.save_warehouse("acme", {"name": "Own DC"})
    tpl = c.orders.save_warehouse("acme", {"name": "3PL", "kind": "3pl", "webhook_url": "https://n8n.example.com/webhook/3pl"})
    c.orders.save_routing("acme", {"default_warehouse_id": own["id"], "split_by_stock": True})
    for sku, bin_ in (("MAT", "B-02"), ("BLOCK", "A-01"), ("STRAP", None)):
        c.erp.upsert_item("acme", {"sku": sku, "name": sku.title(), "attributes": {"bin": bin_} if bin_ else {}})
    c.erp.upsert_item("acme", {"sku": "SET", "name": "Set", "components": [{"sku": "MAT", "quantity": 1}, {"sku": "STRAP", "quantity": 1}]})
    c.inventory.adjust("acme", "MAT", own["id"], 5, "danny")
    c.inventory.adjust("acme", "STRAP", own["id"], 5, "danny")
    c.inventory.adjust("acme", "BLOCK", tpl["id"], 5, "danny")
    shop("own")["orders"] = [order("S1", 30, [{"sku": "MAT", "quantity": 1, "price": 20}, {"sku": "BLOCK", "quantity": 2, "price": 5}]),
                             order("S2", 20, [{"sku": "BLOCK", "quantity": 1, "price": 5}]),
                             order("S3", 10, [{"sku": "SET", "quantity": 2, "price": 30}])]
    shop("own")["orders"][0]["customer"] = {"id": "c1", "name": "Ann Lee", "email": "ann@example.com"}
    hub.sync("acme", sho["id"], NOW)
    k1, k2, k3 = (f"{sho['id']}:S{i}" for i in (1, 2, 3))
    split = c.orders.route("acme", k1, "danny")
    assert [s["warehouse_id"] for s in split["shipments"]] == [own["id"], tpl["id"]]  # MAT from own DC, BLOCK from the 3PL
    assert booked == [("https://n8n.example.com/webhook/3pl", f"fulfil:{k1}:{tpl['id']}", [{"sku": "BLOCK", "quantity": 2, "price": 5}])]
    assert c.orders.route("acme", k2, "danny")["warehouse_id"] == tpl["id"]  # the 3PL is the only one with blocks
    assert c.orders.route("acme", k3, "danny")["warehouse_id"] == own["id"]

    pick = c.orders.picklist("acme", own["id"])
    assert [(line["sku"], line["quantity"]) for line in pick["lines"]] == [("MAT", 3.0), ("STRAP", 2.0)]  # bin order, kit expanded
    assert [o["external_id"] for o in pick["orders"]] == ["S1", "S3"] and pick["units"] == 5
    assert [line["sku"] for line in c.orders.picklist("acme", tpl["id"])["lines"]] == ["BLOCK"]
    slips = c.orders.packing_slips("acme", [k1, k3])
    assert slips[0]["customer_name"] == "Ann Lee" and slips[0]["lines"][0] == {"sku": "MAT", "name": "Mat", "quantity": 1, "bin": "B-02"}
    assert slips[1]["warehouse"] == "Own DC"

    # shipping a split order books sales from both warehouses
    c.orders.ship("acme", k1, "danny")
    hand = c.inventory.on_hand("acme")
    assert hand[("MAT", own["id"])] == 4 and hand[("BLOCK", tpl["id"])] == 3


def test_order_rules_api(env):  # noqa: F811
    client, _, _ = env
    SHOPS.clear()
    admin, planner, auditor = auth(client, "root"), auth(client), auth(client, "ada")
    hub = client.app.state.channel_hub
    hub.types["shopify"] = priced_type("shopify")
    conn = hub.add("default", "shopify", "Own shop", {"shop": "s", "token": "good"})
    shop("s")["orders"] = [order("1", 5, [{"sku": "MAT", "quantity": 1, "price": 500}], total=500), order("2", 4, [{"sku": "MAT", "quantity": 1, "price": 5}])]
    hub.sync("default", conn["id"], NOW)
    wh = client.post("/api/v1/commerce/warehouses", headers=planner, json={"name": "DC"}).json()
    client.put("/api/v1/commerce/routing", headers=admin, json={"default_warehouse_id": wh["id"]})
    assert client.post("/api/v1/commerce/order-rules", headers=auditor, json={"name": "x", "tags": ["a"]}).status_code == 403
    rule = client.post("/api/v1/commerce/order-rules", headers=planner, json={"name": "Big", "min_total": 100, "hold_reason": "review"})
    assert rule.status_code == 201
    keys = [f"{conn['id']}:1", f"{conn['id']}:2"]
    result = client.post("/api/v1/commerce/orders-batch", headers=planner, json={"keys": keys, "action": "route"}).json()
    assert result["done"] == keys
    assert [o["external_id"] for o in client.get("/api/v1/commerce/orders?status=on_hold", headers=auditor).json()["orders"]] == ["1"]
    assert client.post(f"/api/v1/commerce/orders/{keys[0]}/release", headers=planner).json()["status"] == "routed"
    assert client.get(f"/api/v1/commerce/picklist?warehouse_id={wh['id']}", headers=auditor).json()["units"] == 2
    assert len(client.post("/api/v1/commerce/packing-slips", headers=auditor, json={"keys": keys}).json()["slips"]) == 2
    assert client.post("/api/v1/commerce/orders-batch", headers=planner, json={"keys": [], "action": "route"}).status_code == 422
    assert client.delete(f"/api/v1/commerce/order-rules/{rule.json()['id']}", headers=planner).json()["deleted"] == rule.json()["id"]
    client.put("/api/v1/admin/hub/products/orders", headers=admin, json={"enabled": False})
    assert client.get(f"/api/v1/commerce/picklist?warehouse_id={wh['id']}", headers=planner).status_code == 403
    assert client.get("/api/v1/commerce/order-rules", headers=planner).status_code == 403
