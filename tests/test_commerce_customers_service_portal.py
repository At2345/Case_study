"""Customer insights (RFM, CLV, churn), service macros/SLA/rules/actions, and the customer return portal."""
from datetime import datetime, timedelta, timezone

import pytest

from app.commerce.insights import quintile
from app.commerce.portal import ReturnPortal
from tests.test_api import auth, env  # noqa: F401  (fixture reuse)
from tests.test_channels_hub import SHOPS, shop
from tests.test_commerce_orders_pricing import NOW, priced_type, world  # noqa: F401


def ordered(oid, days_ago, email, name="Ann Lee", sku="MAT", total=20.0, qty=1):
    at = (NOW - timedelta(days=days_ago)).isoformat()
    return {"external_id": oid, "status": "open", "created_at": at, "updated_at": at, "currency": "EUR", "total": total,
            "country": "DE", "lines": [{"sku": sku, "quantity": qty, "price": total / qty}],
            "customer": {"id": email, "email": email, "name": name}}


def load(hub, conn, key, orders):
    shop(key)["orders"] = orders
    hub.store.update_connection("acme", conn["id"], cursor={"orders_since": (NOW - timedelta(days=400)).isoformat()})
    hub.sync("acme", conn["id"], NOW)


def test_quintile():
    values = sorted([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    assert quintile(values, 10) == 5 and quintile(values, 1) == 1 and quintile(values, 1, higher_is_better=False) == 5
    assert quintile([], 3) == 3


def test_rfm_segments_clv_churn_and_profile(world):
    c, hub, amz, sho = world
    orders = [ordered(f"V{i}", 5 + 20 * i, "vip@example.com", "Vera Ip", total=200) for i in range(6)]       # frequent, recent
    orders += [ordered(f"L{i}", 200 + 30 * i, "lost@example.com", "Lou St", total=150) for i in range(5)]   # frequent, gone quiet
    orders += [ordered("N1", 2, "new@example.com", "Nia Ew")]
    orders += [ordered(f"O{i}", 300, f"old{i}@example.com", f"Old {i}") for i in range(3)]
    orders += [ordered(f"R{i}", 1 + i, f"recent{i}@example.com", f"Rec {i}") for i in range(10)]  # most buyers are recent
    load(hub, amz, "amz", orders)
    rows = {r["key"]: r for r in c.insights.scored("acme", now=NOW)}
    vip, lost, new = rows["vip@example.com"], rows["lost@example.com"], rows["new@example.com"]
    assert vip["segment"] == "Champions" and vip["churn_risk"] == "low" and vip["typical_gap_days"] == 20.0
    assert lost["segment"] in ("Can't lose them", "At risk") and lost["churn_risk"] == "high"
    assert new["segment"] == "New" and new["orders"] == 1
    assert vip["clv_12m"] > lost["clv_12m"] > 0 and vip["next_order_expected"] == (NOW - timedelta(days=5) + timedelta(days=20)).date().isoformat()
    seg = c.insights.segments("acme")
    assert seg["customers"] == 16 and sum(s["customers"] for s in seg["segments"]) == 16 and all(s["advice"] for s in seg["segments"])

    c.insights.save_profile("acme", "vip@example.com", ["VIP", " vip-2 ", ""], "prefers DHL", "danny")
    with pytest.raises(KeyError):
        c.insights.save_profile("acme", "nobody@example.com", [], None, "danny")
    detail = c.insights.detail("acme", "vip@example.com")
    assert detail["tags"] == ["VIP", "vip-2"] and detail["note"] == "prefers DHL" and detail["segment"] == "Champions"
    assert [e["type"] for e in detail["timeline"]][:1] == ["order"] and len(detail["timeline"]) == 6
    # erasure also clears the profile and return references
    c.returns.register("acme", {"sku": "MAT", "reason": "other", "customer_key": "vip@example.com"}, "danny")
    c.crm.erase("acme", "vip@example.com")
    assert c.store.find("acme", "customer", "vip@example.com") is None
    assert all(r["customer_key"] is None for r in c.store.list("acme", "return"))


def test_service_macros_sla_rules_and_actions(world, monkeypatch):
    c, hub, amz, sho = world
    load(hub, amz, "amz", [ordered("A1", 3, "ann@example.com"), ordered("A2", 1, "ann@example.com", sku="MUG", total=9)])
    c.orders.save_warehouse("acme", {"name": "DC"})
    c.orders.ship("acme", f"{amz['id']}:A1", "danny", "DHL", "JD42")
    m = c.support.save_macro("acme", {"name": "WISMO", "topic": "where_is_my_order",
                                      "text": "Hi {{customer_first_name}}, order {{order_number}} is {{order_status}} via {{carrier}} ({{tracking}}). {{shop_name}}"})
    with pytest.raises(ValueError, match="unknown placeholders"):
        c.support.save_macro("acme", {"name": "bad", "text": "Hi {{password}}"})
    with pytest.raises(ValueError, match="macro nope not found"):
        c.support.save_settings("acme", {"rules": [{"topic": "damaged", "macro_id": "nope"}]})
    with pytest.raises(ValueError, match="targets"):
        c.support.save_settings("acme", {"first_response_hours": 48, "resolution_hours": 24})
    c.support.save_settings("acme", {"shop_name": "Acme", "first_response_hours": 4, "resolution_hours": 48,
                                     "rules": [{"topic": "damaged", "priority": "high", "tags": ["quality"]},
                                               {"topic": "where_is_my_order", "macro_id": m["id"]}]})
    wismo = c.support.open("acme", {"subject": "Where is my parcel?", "message": "not arrived", "customer_name": "Ann Lee",
                                    "customer_email": "ann@example.com", "order_key": f"{amz['id']}:A1"}, "danny")
    broken = c.support.open("acme", {"subject": "Broken mug", "message": "it is broken", "customer_name": "Ann Lee",
                                     "order_key": f"{amz['id']}:A2"}, "danny")
    assert wismo["suggested_macro"] == m["id"] and broken["priority"] == "high" and broken["tags"] == ["quality"]
    text = c.support.render_macro("acme", wismo["id"], m["id"])["text"]
    assert text == "Hi Ann, order A1 is shipped via DHL (JD42). Acme"

    # SLA: backdate the damaged case by 5 hours -> first response breached; the reply stops the clock
    old = c.store.get("acme", "case", broken["id"])
    c.store.put("acme", "case", broken["id"], old, at=(datetime.now(timezone.utc) - timedelta(hours=5)).isoformat())
    cases = c.support.cases("acme")
    assert cases[0]["id"] == broken["id"] and cases[0]["sla"]["first_response_breached"] is True  # high priority first
    assert next(k for k in cases if k["id"] == wismo["id"])["sla"]["first_response_breached"] is False
    c.support.reply("acme", wismo["id"], text, "danny")
    assert next(k for k in c.support.cases("acme") if k["id"] == wismo["id"])["sla"]["responded_at"]

    # order actions from the case
    acted = c.support.action("acme", broken["id"], "start_return", "danny")
    assert acted["messages"][-1]["direction"] == "note" and "Return started for MUG" in acted["messages"][-1]["text"]
    ret = c.returns.list("acme")[0]
    assert ret["reason"] == "damaged" and ret["order_key"] == f"{amz['id']}:A2" and ret["refund_amount"] == 9
    with pytest.raises(ValueError, match="create a return"):
        c.support.action("acme", wismo["id"], "cancel_order", "danny")  # already shipped
    c.support.action("acme", broken["id"], "cancel_order", "danny")
    with pytest.raises(ValueError):
        c.support.action("acme", broken["id"], "refund_everything", "danny")


def test_return_portal(world):
    c, hub, amz, sho = world
    load(hub, sho, "own", [ordered("W1", 10, "ann@example.com", qty=2, total=40), ordered("W2", 60, "ann@example.com"),
                           ordered("W3", 5, "bob@example.com", sku="GIFT", total=25)])
    c.erp.upsert_item("acme", {"sku": "MAT", "name": "Yoga mat"})
    c.erp.upsert_item("acme", {"sku": "MUG", "name": "Mug"})
    c.erp.upsert_item("acme", {"sku": "GIFT", "name": "Gift card", "category": "vouchers"})
    portal = ReturnPortal(c)
    p = portal.save_policy("acme", {"enabled": False, "window_days": 30, "non_returnable_categories": ["vouchers"],
                                    "store_credit_bonus_pct": 0.1, "shop_name": "Acme"})
    token = p["token"]
    with pytest.raises(KeyError):
        portal.info(token)  # switched off
    portal.save_policy("acme", {"enabled": True})
    assert portal.policy("acme")["token"] == token and portal.info(token)["window_days"] == 30
    with pytest.raises(KeyError, match="could not find"):
        portal.lookup(token, "W1", "someone@else.com")
    with pytest.raises(KeyError):
        portal.lookup("x" * 24, "W1", "ann@example.com")
    info = portal.lookup(token, "W1", " ANN@example.com ")
    assert info["lines"][0]["returnable"] is True and info["lines"][0]["quantity"] == 2
    assert portal.lookup(token, "W2", "ann@example.com")["lines"][0]["reason_not"].startswith("The 30-day return window ended")
    assert portal.lookup(token, "W3", "bob@example.com")["lines"][0]["reason_not"] == "This item cannot be returned."

    with pytest.raises(ValueError, match="at most 2"):
        portal.request(token, "W1", "ann@example.com", [{"sku": "MAT", "quantity": 3, "reason": "too_small"}], "refund")
    with pytest.raises(ValueError, match="Choose the item"):
        portal.request(token, "W1", "ann@example.com", [{"sku": "MAT", "quantity": 1}], "exchange", exchange_sku="NOPE")
    done = portal.request(token, "W1", "ann@example.com", [{"sku": "MAT", "quantity": 1, "reason": "too_small"}], "store_credit")
    assert done["rma"].startswith("RMA-") and done["store_credit"] == 22.0  # 20 + 10% bonus
    assert portal.lookup(token, "W1", "ann@example.com")["lines"][0]["quantity"] == 1
    ex = portal.request(token, "W1", "ann@example.com", [{"sku": "MAT", "quantity": 1}], "exchange", exchange_sku="MUG")
    assert ex["resolution"] == "exchange"
    assert portal.lookup(token, "W1", "ann@example.com")["lines"][0]["reason_not"] == "A return for this item is already registered."

    r = c.returns.list("acme", "requested")[0]
    with pytest.raises(ValueError, match="mark it received"):
        c.returns.grade("acme", r["id"], "A", "danny")
    assert c.profit.margins("acme")["totals"]["returns"] == 0  # not arrived: no refund booked yet
    c.returns.receive("acme", r["id"], "danny")
    assert c.returns.grade("acme", r["id"], "A", "danny")["status"] == "graded"
    with pytest.raises(ValueError):
        c.returns.receive("acme", r["id"], "danny")
    old = token
    assert portal.rotate("acme")["token"] != old
    with pytest.raises(KeyError):
        portal.info(old)


def test_customers_service_portal_api(env):  # noqa: F811
    client, _, _ = env
    SHOPS.clear()
    admin, planner, auditor = auth(client, "root"), auth(client), auth(client, "ada")
    hub = client.app.state.channel_hub
    hub.types["shopify"] = priced_type("shopify")
    conn = hub.add("default", "shopify", "Own shop", {"shop": "s", "token": "good"})
    shop("s")["orders"] = [ordered("1", 3, "ann@example.com"), ordered("2", 40, "ann@example.com")]
    hub.store.update_connection("default", conn["id"], cursor={"orders_since": (NOW - timedelta(days=100)).isoformat()})
    hub.sync("default", conn["id"], NOW)
    client.post("/api/v1/commerce/items", headers=planner, json={"sku": "MAT", "name": "Mat"})

    scored = client.get("/api/v1/commerce/customers-scored", headers=auditor).json()["customers"]
    assert scored[0]["email"] == "a***@example.com" and scored[0]["segment"]
    assert client.get("/api/v1/commerce/customers-segments", headers=auditor).json()["customers"] == 1
    assert client.put("/api/v1/commerce/customers/ann@example.com/profile", headers=auditor, json={"tags": ["x"]}).status_code == 403
    assert client.put("/api/v1/commerce/customers/ann@example.com/profile", headers=planner, json={"tags": ["VIP"]}).json()["tags"] == ["VIP"]
    assert client.get("/api/v1/commerce/customers/ann@example.com", headers=planner).json()["timeline"][0]["type"] == "order"

    macro = client.post("/api/v1/commerce/cases-macros", headers=planner, json={"name": "Hi", "text": "Hi {{customer_first_name}}"}).json()
    case = client.post("/api/v1/commerce/cases", headers=planner, json={"subject": "Question", "message": "hello",
                                                                          "customer_name": "Ann Lee", "order_key": f"{conn['id']}:1"}).json()
    assert client.post(f"/api/v1/commerce/cases/{case['id']}/macro/{macro['id']}", headers=planner).json()["text"] == "Hi Ann"
    assert client.get("/api/v1/commerce/cases-macros", headers=auditor).json()["placeholders"][0] == "customer_first_name"
    assert "sla" in client.get("/api/v1/commerce/cases", headers=auditor).json()["cases"][0]
    assert client.post(f"/api/v1/commerce/cases/{case['id']}/action", headers=planner, json={"action": "start_return"}).status_code == 200

    assert client.put("/api/v1/commerce/returns-policy", headers=planner, json={"enabled": True}).status_code == 403
    token = client.put("/api/v1/commerce/returns-policy", headers=admin, json={"enabled": True, "shop_name": "Acme", "window_days": 60}).json()["token"]
    assert "token" not in client.get("/api/v1/commerce/returns-policy", headers=planner).json()
    assert client.get(f"/api/v1/public/returns/{token}").json()["shop_name"] == "Acme"  # no login
    assert client.post(f"/api/v1/public/returns/{token}/lookup", json={"order_number": "1", "email": "x@y.z"}).status_code == 404
    lines = client.post(f"/api/v1/public/returns/{token}/lookup", json={"order_number": "1", "email": "ann@example.com"}).json()["lines"]
    assert lines[0]["sku"] == "MAT"
    req = client.post(f"/api/v1/public/returns/{token}/request", json={"order_number": "2", "email": "ann@example.com",
                                                                       "lines": [{"sku": "MAT", "quantity": 1, "reason": "too_large"}],
                                                                       "resolution": "refund"})
    assert req.status_code == 201 and req.json()["refund"] == 20
    rid = client.get("/api/v1/commerce/returns?status=requested", headers=auditor).json()["returns"][0]["id"]
    assert client.post(f"/api/v1/commerce/returns/{rid}/receive", headers=planner).json()["status"] == "received"
    client.put("/api/v1/admin/hub/products/returns", headers=admin, json={"enabled": False})
    assert client.get(f"/api/v1/public/returns/{token}").status_code == 404
    for _ in range(25):
        last = client.post(f"/api/v1/public/returns/{token}/lookup", json={"order_number": "1", "email": "ann@example.com"})
    assert last.status_code == 429
