"""Stock ledger: movements per warehouse, reserved/available, kits, counts, transfers, publish, hooks."""
import pytest

from tests.test_api import auth, env  # noqa: F401  (fixture reuse)
from tests.test_channels_hub import SHOPS, shop
from tests.test_commerce_orders_pricing import NOW, priced_type, recent, world  # noqa: F401


def setup(c, hub, amz, sho):
    own = c.orders.save_warehouse("acme", {"name": "Own DC"})
    tpl = c.orders.save_warehouse("acme", {"name": "3PL", "kind": "3pl"})
    c.orders.save_routing("acme", {"default_warehouse_id": own["id"]})
    sup = c.erp.upsert_supplier("acme", {"name": "S", "lead_time_days": 5})
    for sku in ("MAT", "BLOCK"):
        c.erp.upsert_item("acme", {"sku": sku, "name": sku, "cost": 10, "supplier_id": sup["id"]})
    return own, tpl, sup


def test_ledger_levels_reserved_and_kits(world):
    c, hub, amz, sho = world
    own, tpl, _ = setup(c, hub, amz, sho)
    assert c.inventory.has_ledger("acme") is False
    shop("amz")["stock"] = {"MAT": 7, "BLOCK": 4}
    shop("own")["stock"] = {"MAT": 9, "SET": 0}
    hub.sync("acme", amz["id"], NOW)
    hub.sync("acme", sho["id"], NOW)
    assert c.inventory.opening_from_channels("acme", own["id"], "danny") == {"skus": 2, "units": 13.0}  # highest figure per SKU
    assert c.inventory.opening_from_channels("acme", own["id"], "danny")["skus"] == 0  # only once
    c.inventory.adjust("acme", "BLOCK", tpl["id"], 6, "danny", "found")
    with pytest.raises(ValueError):
        c.inventory.move("acme", "MAT", own["id"], 1, "teleport", "danny")

    c.erp.upsert_item("acme", {"sku": "SET", "name": "Mat + 2 blocks", "components": [{"sku": "MAT", "quantity": 1},
                                                                                       {"sku": "BLOCK", "quantity": 2}]})
    with pytest.raises(ValueError, match="another existing item"):
        c.erp.upsert_item("acme", {"sku": "BAD", "name": "x", "components": [{"sku": "NOPE", "quantity": 1}]})
    with pytest.raises(ValueError, match="kit cannot contain"):
        c.erp.upsert_item("acme", {"sku": "BAD", "name": "x", "components": [{"sku": "SET", "quantity": 1}]})
    with pytest.raises(ValueError, match="kits have no stock"):
        c.inventory.adjust("acme", "SET", own["id"], 1, "danny")

    # a new order of 2 sets reserves 2 mats and 4 blocks company-wide
    shop("own")["orders"] = [{**recent("S1", 5), "lines": [{"sku": "SET", "quantity": 2, "price": 40}]}]
    hub.sync("acme", sho["id"], NOW)
    avail = c.inventory.available("acme")
    assert avail["MAT"] == 7 and avail["BLOCK"] == 6 and avail["SET"] == 3  # min(7/1, 6/2)
    levels = c.inventory.levels("acme")
    assert levels["totals"]["on_hand"] == 19 and levels["totals"]["value"] == 190.0
    assert [k["sku"] for k in levels["kits"]] == ["SET"]

    # routing reserves against the warehouse; shipping books sale movements of the components
    key = f"{sho['id']}:S1"
    c.orders.route("acme", key, "danny")
    row = {(r["sku"], r["warehouse_id"]): r for r in c.inventory.levels("acme")["rows"]}
    assert row[("MAT", own["id"])]["reserved"] == 2 and row[("MAT", own["id"])]["available"] == 7
    c.orders.ship("acme", key, "danny", "DHL", "1")
    c.orders.ship("acme", key, "danny", "DHL", "2")  # tracking update: no second sale
    hand = c.inventory.on_hand("acme")
    assert hand[("MAT", own["id"])] == 7 and hand[("BLOCK", own["id"])] == 0  # 4 opening - 2 sets x 2 blocks
    c.inventory.move("acme", "BLOCK", own["id"], -1, "sale", "danny", ref="order:manual")
    assert c.inventory.levels("acme")["totals"]["negative"] == 1  # oversold: shows up for a count
    sales = c.inventory.movements("acme", type_="sale")
    assert {m["sku"]: m["quantity"] for m in sales if m["ref"] == f"order:{key}"} == {"MAT": -2, "BLOCK": -4}


def test_count_transfer_publish_and_hooks(world):
    c, hub, amz, sho = world
    own, tpl, sup = setup(c, hub, amz, sho)
    shop("amz")["stock"] = {"MAT": 1}
    shop("own")["stock"] = {"MAT": 1, "BLOCK": 1}
    hub.sync("acme", amz["id"], NOW)
    hub.sync("acme", sho["id"], NOW)
    c.inventory.adjust("acme", "MAT", own["id"], 20, "danny")
    count = c.inventory.count("acme", own["id"], [{"sku": "MAT", "counted": 18}, {"sku": "BLOCK", "counted": 5}], "danny")
    assert {line["sku"]: line["difference"] for line in count["lines"]} == {"MAT": -2, "BLOCK": 5}
    with pytest.raises(ValueError):
        c.inventory.count("acme", own["id"], [{"sku": "MAT", "counted": -1}], "danny")
    c.inventory.transfer("acme", "MAT", own["id"], tpl["id"], 8, "danny")
    with pytest.raises(ValueError, match="only 10"):
        c.inventory.transfer("acme", "MAT", own["id"], tpl["id"], 11, "danny")
    assert c.inventory.on_hand("acme")[("MAT", tpl["id"])] == 8

    result = c.inventory.publish("acme", "danny")
    assert result["errors"] == [] and result["applied"] == 3  # MAT on both channels, BLOCK on the shop
    assert shop("amz")["stock"]["MAT"] == 18 and shop("own")["stock"]["BLOCK"] == 5
    assert c.inventory.publish("acme", "danny")["applied"] == 0  # nothing changed

    # goods receipt and restocked returns book movements into the default warehouse
    po = c.erp.create_po("acme", sup["id"], [{"sku": "MAT", "quantity": 5}], "danny")
    c.erp.send_po("acme", po["id"], "danny")
    c.erp.receive("acme", po["id"], [{"sku": "MAT", "quantity": 5}], "danny", warehouse_id=tpl["id"])
    r = c.returns.register("acme", {"sku": "MAT", "reason": "changed_mind"}, "danny")
    c.returns.grade("acme", r["id"], "A", "danny")
    closed = c.returns.close("acme", r["id"], "danny")
    assert closed["restocked_into"] == own["id"]
    types = [m["type"] for m in c.inventory.movements("acme", sku="MAT")]
    assert types[:2] == ["return", "receipt"]
    # purchasing now reads the ledger instead of channel stock
    assert {r["sku"]: r["on_hand"] for r in c.purchasing.suggestions("acme")["suggestions"]}["MAT"] == 24


def test_stock_api(env):  # noqa: F811
    client, _, _ = env
    SHOPS.clear()
    admin, planner, auditor = auth(client, "root"), auth(client), auth(client, "ada")
    hub = client.app.state.channel_hub
    hub.types["shopify"] = priced_type("shopify")
    conn = hub.add("default", "shopify", "Own shop", {"shop": "s", "token": "good"})
    shop("s")["stock"] = {"MAT": 4}
    hub.sync("default", conn["id"], NOW)
    client.post("/api/v1/commerce/items", headers=planner, json={"sku": "MAT", "name": "Mat", "cost": 2})
    wh = client.post("/api/v1/commerce/warehouses", headers=planner, json={"name": "DC"}).json()
    assert client.post("/api/v1/commerce/stock/opening", headers=auditor, json={"warehouse_id": wh["id"]}).status_code == 403
    assert client.post("/api/v1/commerce/stock/opening", headers=planner, json={"warehouse_id": wh["id"]}).json()["units"] == 4
    assert client.post("/api/v1/commerce/stock/adjust", headers=planner,
                       json={"sku": "MAT", "warehouse_id": wh["id"], "quantity": "x"}).status_code == 422
    assert client.post("/api/v1/commerce/stock/adjust", headers=planner,
                       json={"sku": "MAT", "warehouse_id": "nope", "quantity": 1}).status_code == 404
    client.post("/api/v1/commerce/stock/count", headers=planner, json={"warehouse_id": wh["id"], "counts": [{"sku": "MAT", "counted": 10}]})
    levels = client.get("/api/v1/commerce/stock", headers=auditor).json()
    assert levels["rows"][0]["on_hand"] == 10 and levels["totals"]["value"] == 20
    assert [m["type"] for m in client.get("/api/v1/commerce/stock/moves?sku=MAT", headers=auditor).json()["moves"]] == ["adjustment", "opening"]
    assert client.post("/api/v1/commerce/stock/publish", headers=planner, json={}).json()["applied"] == 1
    assert shop("s")["stock"]["MAT"] == 10
    client.put("/api/v1/admin/hub/products/erp", headers=admin, json={"enabled": False})
    assert client.get("/api/v1/commerce/stock", headers=planner).status_code == 403
