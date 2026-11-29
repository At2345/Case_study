"""Purchasing (reorder suggestions, POs from suggestions, scorecards) and Profit (margins after fees and costs)."""
import pytest

from app.commerce.store import now_iso
from tests.test_api import auth, env  # noqa: F401  (fixture reuse)
from tests.test_channels_hub import SHOPS, shop
from tests.test_commerce_orders_pricing import NOW, priced_type, recent, world  # noqa: F401


def setup_sales(c, hub, amz, sho):
    shop("amz")["orders"] = [recent(f"A{i}", 60 * 24 * i + 5, sku="MAT", total=30.0) for i in range(6)]
    shop("amz")["orders"].append(recent("AX", 30, sku="MAT", status="Canceled"))
    shop("own")["orders"] = [recent("S1", 15, sku="MUG", total=10.0)]
    shop("amz")["stock"] = {"MAT": 2, "MUG": 9}
    shop("own")["stock"] = {"MAT": 2, "MUG": 9}
    hub.sync("acme", amz["id"], NOW)
    hub.sync("acme", sho["id"], NOW)
    sup = c.erp.upsert_supplier("acme", {"name": "Mats Ltd", "lead_time_days": 14})
    c.erp.upsert_item("acme", {"sku": "MAT", "name": "Mat", "cost": 12, "supplier_id": sup["id"]})
    c.erp.upsert_item("acme", {"sku": "MUG", "name": "Mug"})
    return sup


def test_reorder_suggestions_and_purchase_orders(world):
    c, hub, amz, sho = world
    sup = setup_sales(c, hub, amz, sho)
    rows = {r["sku"]: r for r in c.purchasing.suggestions("acme")["suggestions"]}
    mat = rows["MAT"]
    # 6 sold in 30 days -> 0.2/day; horizon 14 + 7 + 30 = 51 -> target 10.2; pooled stock 2 -> ceil(8.2) = 9
    assert mat["daily_velocity"] == 0.2 and mat["on_hand"] == 2 and mat["suggested_quantity"] == 9
    assert mat["urgent"] is True and mat["days_of_cover"] == 10.0  # 10 days of stock < 14 days lead time
    assert rows["MUG"]["suggested_quantity"] == 0 and rows["MUG"]["note"] == "no supplier on the item"

    c.purchasing.save_settings("acme", {"stock_mode": "separate"})
    assert {r["sku"]: r for r in c.purchasing.suggestions("acme")["suggestions"]}["MAT"]["on_hand"] == 4
    with pytest.raises(ValueError):
        c.purchasing.save_settings("acme", {"window_days": 0})

    pos = c.purchasing.create_pos("acme", "danny")
    assert len(pos) == 1 and pos[0]["supplier_id"] == sup["id"] and pos[0]["source"] == "reorder"
    assert pos[0]["lines"][0]["quantity"] == 7  # separate mode: ceil(10.2 - 4) = 7
    assert c.purchasing.create_pos("acme", "danny", skus=["MUG"]) == []
    # drafts are not "on order"; once sent they are
    c.erp.send_po("acme", pos[0]["id"], "danny")
    assert {r["sku"]: r for r in c.purchasing.suggestions("acme")["suggestions"]}["MAT"]["suggested_quantity"] == 0


def test_supplier_scorecards(world):
    c, hub, amz, sho = world
    sup = setup_sales(c, hub, amz, sho)
    po = c.erp.create_po("acme", sup["id"], [{"sku": "MAT", "quantity": 10}], "danny")
    c.erp.send_po("acme", po["id"], "danny")
    c.erp.receive("acme", po["id"], [{"sku": "MAT", "quantity": 8}], "danny")
    card = c.purchasing.scorecards("acme")[0]
    assert card["purchase_orders"] == 1 and card["received"] == 0 and card["on_time_rate"] is None
    assert card["open_value"] == 120.0
    c.erp.receive("acme", po["id"], [{"sku": "MAT", "quantity": 2}], "danny")
    card = c.purchasing.scorecards("acme")[0]
    assert card["received"] == 1 and card["on_time_rate"] == 1.0 and card["fill_rate"] == 1.0 and card["open_value"] == 0
    assert card["ack_rate"] is None  # sent manually, not by EDI


def test_profit_margins(world):
    c, hub, amz, sho = world
    setup_sales(c, hub, amz, sho)
    c.store.put("acme", "return", "r1", {"sku": "MAT", "connection_id": amz["id"], "refund_amount": 30.0, "created_at": now_iso()})
    by_sku = {r["sku"]: r for r in c.profit.margins("acme")["rows"]}
    mat = by_sku["MAT"]  # 6 x 30 = 180 revenue, 15% fee 27, cogs 72, return 30 -> 51
    assert mat["revenue"] == 180 and mat["fees"] == 27 and mat["cogs"] == 72 and mat["returns"] == 30 and mat["contribution"] == 51
    assert by_sku["MUG"]["missing_cost_units"] == 1 and by_sku["MUG"]["fees"] == 0.2
    result = c.profit.margins("acme", group_by="channel")
    assert {r["channel"] for r in result["rows"]} == {"Amazon DE", "Own shop"}
    assert result["totals"]["revenue"] == 190 and any("landed cost" in w for w in result["warnings"])
    assert len(c.profit.margins("acme", days=2)["rows"]) == 2  # MAT (A0, A1, return) and MUG
    with pytest.raises(ValueError):
        c.profit.margins("acme", group_by="nope")


def test_purchasing_profit_api(env):  # noqa: F811
    client, _, _ = env
    SHOPS.clear()
    admin, planner, auditor = auth(client, "root"), auth(client), auth(client, "ada")
    hub = client.app.state.channel_hub
    hub.types["shopify"] = priced_type("shopify")
    conn = hub.add("default", "shopify", "Own shop", {"shop": "s", "token": "good"})
    shop("s")["orders"] = [recent(str(i), 60 * i + 5, total=25.0) for i in range(3)]
    shop("s")["stock"] = {"MAT": 1}
    hub.sync("default", conn["id"], NOW)
    sup = client.post("/api/v1/commerce/suppliers", headers=planner, json={"name": "S", "lead_time_days": 5}).json()
    client.post("/api/v1/commerce/items", headers=planner, json={"sku": "MAT", "name": "Mat", "cost": 10, "supplier_id": sup["id"]})

    rows = client.get("/api/v1/commerce/reorder", headers=auditor).json()["suggestions"]
    assert rows[0]["sku"] == "MAT" and rows[0]["suggested_quantity"] > 0
    assert client.post("/api/v1/commerce/reorder/purchase-orders", headers=auditor, json={}).status_code == 403
    pos = client.post("/api/v1/commerce/reorder/purchase-orders", headers=planner, json={}).json()["purchase_orders"]
    assert pos[0]["status"] == "draft"
    assert client.put("/api/v1/commerce/reorder/settings", headers=planner, json={"stock_mode": "x"}).status_code == 422
    assert client.get("/api/v1/commerce/reorder/scorecards", headers=auditor).json()["suppliers"][0]["name"] == "S"

    profit = client.get("/api/v1/commerce/profit?group_by=sku", headers=auditor).json()
    assert profit["totals"]["revenue"] == 75 and profit["rows"][0]["cogs"] == 30
    assert client.get("/api/v1/commerce/profit?group_by=bad", headers=auditor).status_code == 422
    client.put("/api/v1/admin/hub/products/profit", headers=admin, json={"enabled": False})
    assert client.get("/api/v1/commerce/profit", headers=planner).status_code == 403
    assert client.get("/api/v1/commerce/reorder", headers=planner).status_code == 200
