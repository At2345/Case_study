"""Catalogue (completeness, GTIN, description drafts), Returns (grading, no destruction, restock), Service inbox."""
import pytest

from app.commerce.catalogue import template_description
from app.commerce.service import Commerce
from app.commerce.support import classify
from tests.test_api import auth, env  # noqa: F401  (fixture reuse)
from tests.test_channels_hub import SHOPS, shop
from tests.test_commerce_orders_pricing import NOW, priced_type, recent, world  # noqa: F401

GOOD_GTIN = "4006381333931"


class FakeLlm:
    def __init__(self, text="", fail=False):
        self.text, self.fail, self.calls = text, fail, []

    def generate(self, system, user):
        self.calls.append(user)
        if self.fail:
            raise RuntimeError("ollama down")
        return self.text


def test_catalogue_completeness_per_channel(world):
    c, hub, amz, sho = world
    for conn, key in ((amz, "amz"), (sho, "own")):
        shop(key)["stock"] = {"MAT": 3}
        hub.sync("acme", conn["id"], NOW)
    c.erp.upsert_item("acme", {"sku": "MAT", "name": "Yoga mat 6 mm", "price": 29.9, "category": "sport",
                               "images": ["https://img/1.jpg"], "description": "x" * 200})
    row = c.catalogue.products("acme")[0]
    ready = {ch["name"]: ch["ready"] for ch in row["channels"]}
    assert ready == {"Amazon DE": False, "Own shop": True}  # Amazon needs GTIN and brand
    assert set(row["issues"]) == {"no GTIN/EAN", "no brand"} and row["completeness"] == round(1 - 2 / 7, 3)
    c.erp.upsert_item("acme", {"sku": "MAT", "name": "Yoga mat 6 mm", "price": 29.9, "category": "sport", "brand": "Acme",
                               "gtin": GOOD_GTIN, "images": ["https://img/1.jpg"], "description": "x" * 200})
    assert c.catalogue.products("acme")[0]["completeness"] == 1.0
    assert c.catalogue.products("acme", q="nothing") == []


def test_description_drafts_local_ai_and_fallback(tmp_path):
    llm = FakeLlm("A grippy 6 mm mat.")
    c = Commerce(tmp_path / "c.db", None, lambda: llm)
    c.erp.upsert_item("acme", {"sku": "MAT", "name": "Yoga mat", "brand": "Acme", "attributes": {"thickness": "6 mm"}, "cost": 3})
    draft = c.catalogue.draft_description("acme", "MAT")
    assert draft == {"sku": "MAT", "text": "A grippy 6 mm mat.", "source": "local_ai"}
    assert "cost" not in llm.calls[0] and "thickness" in llm.calls[0]  # only product facts, no costs
    llm.fail = True
    fallback = c.catalogue.draft_description("acme", "MAT")
    assert fallback["source"] == "template" and fallback["text"].startswith("Yoga mat by Acme.")
    assert "thickness: 6 mm" in template_description(c.store.get("acme", "item", "MAT"))
    assert c.catalogue.save_description("acme", "MAT", " Saved ")["description"] == "Saved"
    with pytest.raises(KeyError):
        c.catalogue.draft_description("acme", "NOPE")


def test_returns_grading_disposition_and_restock(world):
    c, hub, amz, sho = world
    shop("own")["stock"] = {"MAT": 3}
    hub.sync("acme", sho["id"], NOW)
    sup = c.erp.upsert_supplier("acme", {"name": "Mats Ltd"})
    c.erp.upsert_item("acme", {"sku": "MAT", "name": "Mat", "supplier_id": sup["id"]})
    r = c.returns.register("acme", {"sku": "MAT", "quantity": 2, "reason": "changed_mind", "order_key": f"{sho['id']}:1",
                                    "refund_amount": 40}, "danny")
    assert r["status"] == "received" and r["connection_id"] == sho["id"]
    with pytest.raises(ValueError, match="grade the return"):
        c.returns.close("acme", r["id"], "danny")
    assert c.returns.grade("acme", r["id"], "A", "danny")["suggested_disposition"] == "restock"
    with pytest.raises(ValueError, match="destruction is not offered"):
        c.returns.close("acme", r["id"], "danny", disposition="destroy")
    with pytest.raises(ValueError, match="only restocked"):
        c.returns.close("acme", r["id"], "danny", disposition="donate", restock_connection=sho["id"])
    closed = c.returns.close("acme", r["id"], "danny", restock_connection=sho["id"])
    assert closed["disposition"] == "restock" and shop("own")["stock"]["MAT"] == 5
    assert [e["event"] for e in closed["timeline"]] == ["received", "graded", "closed"]

    d = c.returns.register("acme", {"sku": "MAT", "reason": "defective"}, "danny")
    assert c.returns.grade("acme", d["id"], "D", "danny")["suggested_disposition"] == "return_to_supplier"
    c.erp.upsert_item("acme", {"sku": "MUG", "name": "Mug"})
    m = c.returns.register("acme", {"sku": "MUG", "reason": "damaged"}, "danny")
    assert c.returns.grade("acme", m["id"], "D", "danny")["suggested_disposition"] == "recycle"  # no supplier
    with pytest.raises(ValueError):
        c.returns.register("acme", {"sku": "MAT", "reason": "bored"}, "danny")
    summary = c.returns.summary("acme")
    assert summary["count"] == 3 and summary["reasons"]["defective"] == 1 and summary["dispositions"] == {"restock": 1}
    # profit counts the refund
    assert c.profit.margins("acme")["totals"]["returns"] == 40


def test_service_inbox_drafts_and_replies(world, monkeypatch):
    c, hub, amz, sho = world
    shop("amz")["orders"] = [recent("A1", 30)]
    hub.sync("acme", amz["id"], NOW)
    key = f"{amz['id']}:A1"
    c.orders.save_warehouse("acme", {"name": "DC"})
    c.orders.ship("acme", key, "danny", "DHL", "JD01")
    case = c.support.open("acme", {"subject": "Where is my parcel?", "message": "It has not arrived", "order_key": key,
                                   "customer_name": "Ann Lee", "customer_email": "Ann@Example.com"}, "danny")
    assert case["topic"] == "where_is_my_order" and case["customer_key"] == "ann@example.com"
    draft = c.support.draft_reply("acme", case["id"])
    assert draft["source"] == "template" and "Hello Ann" in draft["text"] and "JD01" in draft["text"] and "DHL" in draft["text"]

    sent = []
    c.support.save_settings("acme", {"reply_webhook_url": "https://n8n.example.com/webhook/reply"})
    c.support.deliver = lambda url, body, idempotency_key: sent.append((url, body["to"], idempotency_key))
    replied = c.support.reply("acme", case["id"], "On its way: JD01", "danny")
    assert replied["status"] == "waiting" and replied["messages"][-1]["delivered"] is True
    assert sent == [("https://n8n.example.com/webhook/reply", "Ann@Example.com", f"reply:{case['id']}:1")]
    c.support.deliver = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("webhook down"))
    kept = c.support.reply("acme", case["id"], "Second", "danny")["messages"][-1]
    assert kept["delivered"] is False and "webhook down" in kept["delivery_error"]
    assert c.support.add_message("acme", case["id"], "Thanks!")["status"] == "open"
    c.support.close("acme", case["id"], "danny")
    with pytest.raises(ValueError, match="closed"):
        c.support.reply("acme", case["id"], "x", "danny")
    with pytest.raises(ValueError):
        c.support.save_settings("acme", {"reply_webhook_url": "ftp://x"})
    # GDPR erasure reaches cases
    c.crm.erase("acme", "ann@example.com")
    erased = c.store.get("acme", "case", case["id"])
    assert erased["customer_name"] == "(erased)" and erased["messages"][0]["text"] == "(erased)"


def test_classify_topics():
    assert classify("Mein Paket ist kaputt") == "damaged" and classify("I want a refund") == "return"
    assert classify("Please cancel") == "cancel" and classify("Hello") == "other"


def test_catalogue_returns_cases_api(env):  # noqa: F811
    client, _, _ = env
    SHOPS.clear()
    admin, planner, auditor = auth(client, "root"), auth(client), auth(client, "ada")
    hub = client.app.state.channel_hub
    hub.types["shopify"] = priced_type("shopify")
    conn = hub.add("default", "shopify", "Own shop", {"shop": "s", "token": "good"})
    shop("s")["stock"] = {"MAT": 1}
    hub.sync("default", conn["id"], NOW)
    client.post("/api/v1/commerce/items", headers=planner, json={"sku": "MAT", "name": "Yoga mat"})
    assert client.get("/api/v1/commerce/catalogue", headers=auditor).json()["products"][0]["channels"][0]["ready"] is False
    draft = client.post("/api/v1/commerce/catalogue/MAT/draft-description", headers=planner, json={}).json()
    assert draft["source"] == "template"
    assert client.put("/api/v1/commerce/catalogue/MAT/description", headers=planner, json={"text": "Nice"}).json()["description"] == "Nice"
    assert client.post("/api/v1/commerce/catalogue/MAT/draft-description", headers=auditor, json={}).status_code == 403

    r = client.post("/api/v1/commerce/returns", headers=planner, json={"sku": "MAT", "reason": "damaged"}).json()
    assert client.post(f"/api/v1/commerce/returns/{r['id']}/grade", headers=planner, json={"grade": "Z"}).status_code == 422
    client.post(f"/api/v1/commerce/returns/{r['id']}/grade", headers=planner, json={"grade": "A"})
    closed = client.post(f"/api/v1/commerce/returns/{r['id']}/close", headers=planner, json={"restock_connection": conn["id"]}).json()
    assert closed["status"] == "closed" and shop("s")["stock"]["MAT"] == 2
    assert client.get("/api/v1/commerce/returns-summary", headers=auditor).json()["count"] == 1

    case = client.post("/api/v1/commerce/cases", headers=planner, json={"subject": "Invoice", "message": "Need my invoice",
                                                                          "customer_email": "bob@example.com"}).json()
    assert client.get("/api/v1/commerce/cases", headers=auditor).json()["cases"][0]["customer_email"] != "bob@example.com"
    assert "invoice" in client.post(f"/api/v1/commerce/cases/{case['id']}/draft", headers=planner).json()["text"]
    assert client.post(f"/api/v1/commerce/cases/{case['id']}/reply", headers=planner, json={"text": " "}).status_code == 422
    assert client.post(f"/api/v1/commerce/cases/{case['id']}/reply", headers=planner, json={"text": "Sent"}).json()["status"] == "waiting"
    assert client.put("/api/v1/commerce/cases-settings", headers=planner, json={}).status_code == 403
    client.put("/api/v1/admin/hub/products/returns", headers=admin, json={"enabled": False})
    assert client.get("/api/v1/commerce/returns-summary", headers=planner).status_code == 403
    assert client.get("/api/v1/commerce/catalogue", headers=planner).status_code == 200
