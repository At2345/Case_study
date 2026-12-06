"""Trading Hub: product registry, role filtering, per-tenant switches and API enforcement."""
import pytest

from app.hub.products import BY_ID, PRODUCTS, HubSettings, product_for_path
from tests.test_api import auth, env  # noqa: F401  (fixture reuse)


def test_registry_and_paths():
    ids = [p.id for p in PRODUCTS]
    assert len(ids) == len(set(ids)) and {"planning", "bi", "audit", "operations", "erp", "crm", "orders", "pricing",
                                          "purchasing", "profit", "catalogue", "returns", "channels", "cover",
                                          "automate", "admin"} == set(ids)
    assert BY_ID["admin"].roles == ("admin",) and BY_ID["admin"].can_disable is False
    assert product_for_path("/api/v1/channels/connections") == "channels"
    assert product_for_path("/api/v1/workflows-templates") == "automate"
    assert product_for_path("/api/v1/commerce/orders/route") == "orders"
    assert product_for_path("/api/v1/channels/webhooks/default/abc") is None
    assert product_for_path("/api/v1/summary") is None
    assert product_for_path("/api/v1/channelsX") is None


def test_switches_per_tenant(tmp_path, db_engine):
    hub = HubSettings(db_engine)
    assert len(hub.for_user("acme", "planner")) == len(PRODUCTS) - 1  # all but Admin
    assert [p["id"] for p in hub.for_user("acme", "admin")][-1] == "admin"
    hub.set_enabled("acme", "cover", False)
    assert "cover" not in [p["id"] for p in hub.for_user("acme", "planner")]
    assert "cover" in [p["id"] for p in hub.for_user("globex", "planner")]  # other tenants unaffected
    assert next(p for p in hub.catalogue("acme") if p["id"] == "cover")["enabled"] is False
    hub.set_enabled("acme", "cover", True)
    assert hub.disabled("acme") == []
    with pytest.raises(ValueError, match="cannot be switched off"):
        hub.set_enabled("acme", "admin", False)
    with pytest.raises(KeyError):
        hub.set_enabled("acme", "nope", False)
    with pytest.raises(ValueError):
        hub.disabled("../etc")


def test_hub_api_and_enforcement(env):  # noqa: F811
    client, _, _ = env
    admin, planner = auth(client, "root"), auth(client)
    mine = client.get("/api/v1/hub/products", headers=planner).json()
    assert mine["hub"] == "Trading Hub" and "admin" not in [p["id"] for p in mine["products"]]
    assert client.get("/api/v1/admin/hub/products", headers=planner).status_code == 403

    assert client.get("/api/v1/channels/connections", headers=planner).status_code == 200
    off = client.put("/api/v1/admin/hub/products/channels", headers=admin, json={"enabled": False})
    assert off.status_code == 200 and not next(p for p in off.json()["products"] if p["id"] == "channels")["enabled"]
    blocked = client.get("/api/v1/channels/connections", headers=planner)
    assert blocked.status_code == 403 and "Channels is switched off" in blocked.json()["detail"]
    assert "channels" not in [p["id"] for p in client.get("/api/v1/hub/products", headers=planner).json()["products"]]
    assert client.get("/api/v1/summary", headers=planner).status_code == 200  # other products unaffected

    key = client.post("/api/v1/admin/api-keys", headers=admin, json={"name": "n8n", "role": "planner"}).json()["key"]
    assert client.get("/api/v1/channels/connections", headers={"Authorization": f"Bearer {key}"}).status_code == 403
    assert client.post("/api/v1/channels/webhooks/default/x", content=b"{}").status_code == 404  # not blocked, unknown

    assert client.put("/api/v1/admin/hub/products/admin", headers=admin, json={"enabled": False}).status_code == 422
    assert client.put("/api/v1/admin/hub/products/nope", headers=admin, json={"enabled": False}).status_code == 404
    client.put("/api/v1/admin/hub/products/channels", headers=admin, json={"enabled": True})
    assert client.get("/api/v1/channels/connections", headers=planner).status_code == 200
