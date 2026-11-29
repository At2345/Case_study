"""Demo workspace (simulated channels, load/remove), product overviews and hub search."""
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet

from app.channels import connector_types
from app.channels.connectors.demo import DemoConnector, effective_type
from app.channels.hub import ChannelHub
from app.channels.store import ChannelStore
from app.channels.vault import Vault
from app.commerce.demo import DemoWorkspace, gtin13
from app.commerce.erp import gtin_ok
from app.commerce.overview import Overview
from app.commerce.service import Commerce
from tests.test_api import auth, env  # noqa: F401  (fixture reuse)

NOW = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def loaded(tmp_path_factory):
    d = tmp_path_factory.mktemp("demo")
    hub = ChannelHub(ChannelStore(d / "c.db"), Vault(Fernet.generate_key()), connector_types())
    c = Commerce(d / "m.db", hub)
    w = DemoWorkspace(c, hub)
    c.erp.upsert_item("acme", {"sku": "MINE", "name": "My own product", "cost": 1})
    status = w.load("acme", "root", now=NOW, days=60)
    return c, hub, w, status


def test_demo_connector_simulates_and_writes(tmp_path):
    conn = DemoConnector({"_data_dir": str(tmp_path), "prefix": "T-", "seed": "x"})
    state = conn.load()
    state["listings"] = {"A": {"rate": 20.0, "price": 10.0, "base_price": 10.0, "stock": 5}}
    state["generated_until"] = (NOW - timedelta(days=3)).isoformat()
    added = conn.simulate(state, NOW)
    assert 0 < added <= 5 and state["listings"]["A"]["stock"] >= 0  # stock-limited
    conn.save(state)
    conn.set_price("A", 12.5)
    conn.set_inventory("A", 40)
    assert conn.fetch_inventory() == [{"sku": "A", "quantity": 40.0}] and conn.load()["listings"]["A"]["price"] == 12.5
    assert effective_type({"type": "demo", "config": {"profile": "amazon"}}) == "amazon"
    assert effective_type({"type": "ebay", "config": {}}) == "ebay"
    assert all(gtin_ok(gtin13(__import__("random").Random(i))) for i in range(20))


def test_demo_load_fills_every_product(loaded):
    c, hub, w, status = loaded
    assert status["loaded"] and status["connections"] == 3 and status["orders"] > 1000
    assert c.store.get("acme", "item", "MINE")["name"] == "My own product"
    assert c.pricing.fees("acme") and sorted(set(c.pricing.fees("acme").values())) == [0.02, 0.12, 0.15]  # imitated channel fees
    assert any(r["urgent"] for r in c.purchasing.suggestions("acme")["suggestions"])
    assert {o["status"] for o in c.orders.inbox("acme")} >= {"shipped", "new"}
    assert len(c.crm.customers("acme")) > 100 and len(c.support.cases("acme")) == 8
    assert c.returns.summary("acme")["count"] > 0 and c.profit.margins("acme")["totals"]["revenue"] > 0
    assert any(r["completeness"] < 1 for r in c.catalogue.products("acme"))
    cards = c.purchasing.scorecards("acme")
    assert len(cards) == 5 and all(x["fill_rate"] is not None for x in cards)
    with pytest.raises(ValueError, match="already loaded"):
        w.load("acme", "root", now=NOW)


def test_overviews(loaded):
    c, hub, w, _ = loaded
    ov = Overview(c, hub)
    for product in Overview.PRODUCTS:
        out = ov.get("acme", product)
        assert out["kpis"] and out["empty"] is False, product
        assert all(t["count"] > 0 and t["link"].startswith("/") for t in out["todos"]), product
    assert any("Urgent" in t["label"] for t in ov.get("acme", "purchasing")["todos"])
    assert ov.get("acme", "erp")["steps"][0]["done"] is True
    with pytest.raises(KeyError):
        ov.get("acme", "planning")


def test_overview_empty_tenant(tmp_path):
    hub = ChannelHub(ChannelStore(tmp_path / "c.db"), Vault(Fernet.generate_key()), connector_types())
    ov = Overview(Commerce(tmp_path / "m.db", hub), hub)
    for product in Overview.PRODUCTS:
        out = ov.get("empty", product)
        assert out["empty"] is True and not any(s["done"] for s in out["steps"]) and out["todos"] == []


def test_demo_remove_keeps_own_data(loaded):
    c, hub, w, _ = loaded
    result = w.remove("acme")
    assert result["removed_connections"] == 3 and result["removed_documents"] > 100
    assert [i["sku"] for i in c.store.list("acme", "item")] == ["MINE"]
    assert hub.store.list_connections("acme") == [] and hub.store.orders("acme") == []
    assert c.store.list("acme", "fulfilment") == [] and c.store.list("acme", "case") == []
    assert w.status("acme") == {"loaded": False}
    with pytest.raises(KeyError):
        w.remove("acme")


def test_demo_overview_search_api(env, monkeypatch):  # noqa: F811
    client, _, _ = env
    import app.commerce.demo as demo_mod
    monkeypatch.setattr(demo_mod, "DAYS", 30)
    admin, planner, auditor = auth(client, "root"), auth(client), auth(client, "ada")
    assert client.get("/api/v1/commerce/overview/orders", headers=planner).json()["empty"] is True
    assert client.post("/api/v1/admin/demo", headers=planner).status_code == 403
    loaded_ = client.post("/api/v1/admin/demo", headers=admin)
    assert loaded_.status_code == 201 and loaded_.json()["connections"] == 3
    assert client.get("/api/v1/admin/demo", headers=auditor).json()["loaded"] is True
    ov = client.get("/api/v1/commerce/overview/purchasing", headers=auditor).json()
    assert ov["empty"] is False and ov["kpis"][0]["label"] == "SKUs to reorder"
    assert client.get("/api/v1/commerce/overview/nope", headers=planner).status_code == 404

    hits = client.get("/api/v1/hub/search?q=yoga", headers=planner).json()["results"]
    assert any(h["type"] == "item" and h["link"] == "/erp/items" for h in hits)
    assert any(h["type"] == "purchase_order" for h in client.get("/api/v1/hub/search?q=PO-", headers=planner).json()["results"])
    people = client.get("/api/v1/hub/search?q=example.com", headers=auditor).json()["results"]
    assert people and all("@example.com" not in h["title"] or "***" in h["title"] or "…" in h["title"] for h in people
                          if h["type"] == "customer")
    client.put("/api/v1/admin/hub/products/erp", headers=admin, json={"enabled": False})
    assert not any(h["type"] == "item" for h in client.get("/api/v1/hub/search?q=yoga", headers=planner).json()["results"])
    assert client.get("/api/v1/commerce/overview/erp", headers=planner).status_code == 403
    assert client.delete("/api/v1/admin/demo", headers=admin).json()["removed_connections"] == 3
    client.put("/api/v1/admin/hub/products/erp", headers=admin, json={"enabled": True})
    first = client.post("/api/v1/commerce/items-from-planning", headers=planner)
    assert first.status_code == 200 and first.json()["created"] > 0
    assert client.post("/api/v1/commerce/items-from-planning", headers=planner).json()["created"] == 0  # idempotent
    assert client.post("/api/v1/commerce/items-from-planning", headers=auditor).status_code == 403
    item = client.get("/api/v1/commerce/items?q=PLN-", headers=planner).json()["items"][0]
    assert item["sku"].startswith("PLN-") and "planning_product_id" in item["attributes"]
