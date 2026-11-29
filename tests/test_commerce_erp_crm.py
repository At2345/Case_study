"""ERP-lite (items, suppliers, purchase orders over EDI, receipts) and CRM-lite (customers from orders)."""
from datetime import datetime, timezone

import pytest
from cryptography.fernet import Fernet

from app.channels.edi import EDI
from app.channels.hub import ChannelHub
from app.channels.store import ChannelStore
from app.channels.vault import Vault
from app.commerce.erp import gtin_ok
from app.commerce.service import Commerce
from tests.test_api import auth, env  # noqa: F401  (fixture reuse)
from tests.test_channels_edi import envelope, transaction
from tests.test_channels_hub import SHOPS, fake_type, order, shop

T0 = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)


@pytest.fixture
def world(tmp_path):
    SHOPS.clear()
    hub = ChannelHub(ChannelStore(tmp_path / "channels" / "c.db"), Vault(Fernet.generate_key()),
                     {"fake": fake_type(), "edi": EDI})
    commerce = Commerce(tmp_path / "commerce.db", hub)
    shop_a = hub.add("acme", "fake", "Shop A", {"shop": "a", "token": "good"})
    supplier_conn = hub.add("acme", "edi", "Supplier EDI", {"sender_id": "ACMEBRAND", "receiver_id": "SUPPLIER01"})
    return commerce, hub, shop_a, supplier_conn, tmp_path


# ---------------------------------------------------------------- items and suppliers
def test_gtin_and_item_rules(world):
    c, hub, a, s, _ = world
    assert gtin_ok("4006381333931") and gtin_ok("96385074") and not gtin_ok("4006381333932") and not gtin_ok("12345")
    item = c.erp.upsert_item("acme", {"sku": "MAT-BLUE", "name": "Yoga mat blue", "cost": 8, "gtin": "4006381333931"})
    assert item["currency"] == "EUR" and item["created_at"]
    with pytest.raises(Exception, match="check digit"):
        c.erp.upsert_item("acme", {"sku": "X", "name": "x", "gtin": "4006381333932"})
    with pytest.raises(ValueError, match="supplier"):
        c.erp.upsert_item("acme", {"sku": "X", "name": "x", "supplier_id": "nope"})
    with pytest.raises(Exception):
        c.erp.upsert_item("acme", {"sku": "bad sku!", "name": "x"})
    assert [i["sku"] for i in c.erp.items("acme", "yoga")] == ["MAT-BLUE"]
    assert c.erp.items("globex") == []  # tenant isolation


def test_import_items_from_channels(world):
    c, hub, a, s, _ = world
    shop("a")["stock"] = {"MAT-BLUE": 10, "MUG": 3}
    shop("a")["orders"] = [order("1", "2026-11-28T10:00:00+00:00")]  # line sku "MAT"
    hub.sync("acme", a["id"], T0)
    c.erp.upsert_item("acme", {"sku": "MUG", "name": "Mug"})
    assert c.erp.import_from_channels("acme") == 2
    assert {i["sku"] for i in c.erp.items("acme")} == {"MAT", "MAT-BLUE", "MUG"}
    assert c.erp.import_from_channels("acme") == 0


def test_supplier_edi_connection_must_be_edi(world):
    c, hub, a, s, _ = world
    with pytest.raises(ValueError, match="EDI partner"):
        c.erp.upsert_supplier("acme", {"name": "Wrong", "edi_connection_id": a["id"]})
    with pytest.raises(KeyError):
        c.erp.upsert_supplier("acme", {"name": "Missing", "edi_connection_id": "nope"})
    sup = c.erp.upsert_supplier("acme", {"name": "Supplier 01", "edi_connection_id": s["id"], "lead_time_days": 21})
    assert sup["id"] and c.erp.suppliers("acme")[0]["lead_time_days"] == 21


# ---------------------------------------------------------------- purchase orders over EDI
def test_purchase_order_lifecycle_over_edi(world):
    c, hub, a, s, root = world
    sup = c.erp.upsert_supplier("acme", {"name": "Supplier 01", "edi_connection_id": s["id"]})
    c.erp.upsert_item("acme", {"sku": "MAT-BLUE", "name": "Mat", "cost": 4.2, "supplier_id": sup["id"], "supplier_sku": "S-77"})
    po = c.erp.create_po("acme", sup["id"], [{"sku": "MAT-BLUE", "quantity": 500}, {"sku": "MUG", "quantity": 100, "unit_price": 1.5}], "danny")
    assert po["status"] == "draft" and po["lines"][0]["unit_price"] == 4.2 and po["total"] == 2250.0
    assert po["number"].startswith("PO-")

    sent = c.erp.send_po("acme", po["id"], "danny")
    assert sent["status"] == "sent" and sent["sent_via"] == "edi" and sent["edi"]["control_number"] == 1
    data = root / "channels" / "data" / "acme" / s["id"]
    text = (data / "outbox" / sent["edi"]["file"]).read_text()
    assert f"BEG*00*SA*{po['number']}" in text and "PO1*1*500*EA*4.20**BP*MAT-BLUE*VP*S-77" in text
    with pytest.raises(ValueError, match="only draft"):
        c.erp.send_po("acme", po["id"], "danny")

    inbox = data / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "ack.x12").write_text(envelope(transaction("855", [f"BAK*00*AD*{po['number']}*20261129"]), kind="PR"))
    hub.sync("acme", s["id"], T0)
    assert c.store.get("acme", "purchase_order", po["id"])["status"] == "acknowledged"
    (inbox / "asn.x12").write_text(envelope(transaction("856", ["BSN*00*SHIP-1*20261129*0900", "TD5**2*DHL", f"PRF*{po['number']}",
                                                                 "LIN**BP*MAT-BLUE", "SN1**500*EA"])))
    (inbox / "inv.x12").write_text(envelope(transaction("810", [f"BIG*20261130*INV-9**{po['number']}", "TDS*225000"]), kind="IN"))
    hub.sync("acme", s["id"], T0)
    shipped = c.store.get("acme", "purchase_order", po["id"])
    assert shipped["status"] == "shipped" and shipped["shipment"]["carrier"] == "DHL" and shipped["invoice"]["total"] == 2250.0
    assert [e["event"] for e in shipped["timeline"]] == ["created", "sent", "edi_po_ack", "edi_ship_notice", "edi_invoice"]

    shop("a")["stock"] = {"MAT-BLUE": 5}
    hub.sync("acme", a["id"], T0)
    part = c.erp.receive("acme", po["id"], [{"sku": "MAT-BLUE", "quantity": 500}], "wh", add_to_connection=a["id"])
    assert part["status"] == "partially_received" and shop("a")["writes"] == [("MAT-BLUE", 505)]
    with pytest.raises(ValueError, match="not on purchase order"):
        c.erp.receive("acme", po["id"], [{"sku": "NOPE", "quantity": 1}], "wh")
    done = c.erp.receive("acme", po["id"], [{"sku": "MUG", "quantity": 100}], "wh")
    assert done["status"] == "received" and done["received_at"]
    assert len(c.erp.receipts("acme", po["id"])) == 2
    with pytest.raises(ValueError, match="cannot receive"):
        c.erp.receive("acme", po["id"], [{"sku": "MUG", "quantity": 1}], "wh")
    with pytest.raises(ValueError, match="cannot be cancelled"):
        c.erp.cancel_po("acme", po["id"], "danny")


def test_manual_supplier_and_rejection(world):
    c, hub, a, s, root = world
    manual = c.erp.upsert_supplier("acme", {"name": "Local workshop"})
    po = c.erp.create_po("acme", manual["id"], [{"sku": "MUG", "quantity": 10}], "danny")
    assert c.erp.send_po("acme", po["id"], "danny")["sent_via"] == "manual"
    assert c.erp.cancel_po("acme", po["id"], "danny")["status"] == "cancelled"
    with pytest.raises(ValueError, match="at least one line"):
        c.erp.create_po("acme", manual["id"], [], "danny")

    edi_sup = c.erp.upsert_supplier("acme", {"name": "EDI", "edi_connection_id": s["id"]})
    po2 = c.erp.send_po("acme", c.erp.create_po("acme", edi_sup["id"], [{"sku": "MUG", "quantity": 1}], "d")["id"], "d")
    inbox = root / "channels" / "data" / "acme" / s["id"] / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "rj.x12").write_text(envelope(transaction("855", [f"BAK*00*RJ*{po2['number']}*20261129"]), kind="PR"))
    hub.sync("acme", s["id"], T0)
    assert c.store.get("acme", "purchase_order", po2["id"])["status"] == "rejected"


# ---------------------------------------------------------------- CRM
def customer_order(oid, at, email=None, cid="9", name="Ann Smith", total=10.0):
    o = order(oid, at, total)
    o["customer"] = {"id": cid, "email": email, "name": name}
    return o


def test_customers_merge_across_channels_and_erase(world):
    c, hub, a, s, _ = world
    b = hub.add("acme", "fake", "Shop B", {"shop": "b", "token": "good"})
    shop("a")["orders"] = [customer_order("1", "2026-11-01T10:00:00+00:00", "Ann@Example.com"),
                           customer_order("2", "2026-11-20T10:00:00+00:00", "ann@example.com", total=30.0),
                           customer_order("3", "2026-11-21T10:00:00+00:00", None, cid="77", name="Bob")]
    shop("b")["orders"] = [customer_order("1", "2026-11-25T10:00:00+00:00", "ann@example.com", cid="x", total=5.0)]
    hub.sync("acme", a["id"], T0)
    hub.sync("acme", b["id"], T0)
    rows = {r["key"]: r for r in c.crm.customers("acme")}
    ann = rows["ann@example.com"]
    assert ann["orders"] == 3 and ann["revenue"] == {"EUR": 45.0} and set(ann["channels"]) == {a["id"], b["id"]}
    assert ann["first_order_at"].startswith("2026-11-01") and ann["last_order_at"].startswith("2026-11-25")
    assert f"{a['id']}:77" in rows  # no e-mail: keyed by channel customer id
    assert [r["key"] for r in c.crm.customers("acme", "bob")] == [f"{a['id']}:77"]
    detail = c.crm.customer("acme", "ann@example.com")
    assert len(detail["orders_list"]) == 3

    assert c.crm.erase("acme", "ann@example.com")["orders_anonymised"] == 3
    assert "ann@example.com" not in {r["key"] for r in c.crm.customers("acme")}
    with pytest.raises(KeyError):
        c.crm.erase("acme", "ann@example.com")


# ---------------------------------------------------------------- API
def test_erp_crm_api(env):  # noqa: F811
    client, _, _ = env
    SHOPS.clear()
    admin, planner, auditor = auth(client, "root"), auth(client), auth(client, "ada")
    assert client.post("/api/v1/commerce/items", headers=auditor, json={"sku": "A", "name": "A"}).status_code == 403
    assert client.post("/api/v1/commerce/items", headers=planner, json={"sku": "A", "name": "A", "gtin": "1"}).status_code == 422
    assert client.post("/api/v1/commerce/items", headers=planner, json={"sku": "A-1", "name": "Item A", "cost": 2}).status_code == 201
    assert client.get("/api/v1/commerce/items", headers=auditor).json()["items"][0]["sku"] == "A-1"
    sup = client.post("/api/v1/commerce/suppliers", headers=planner, json={"name": "Workshop"}).json()
    po = client.post("/api/v1/commerce/purchase-orders", headers=planner,
                     json={"supplier_id": sup["id"], "lines": [{"sku": "A-1", "quantity": 5}]}).json()
    assert po["total"] == 10.0
    assert client.post(f"/api/v1/commerce/purchase-orders/{po['id']}/send", headers=planner).json()["status"] == "sent"
    got = client.post(f"/api/v1/commerce/purchase-orders/{po['id']}/receive", headers=planner,
                      json={"lines": [{"sku": "A-1", "quantity": 5}]}).json()
    assert got["status"] == "received"
    assert len(client.get("/api/v1/commerce/receipts", headers=auditor).json()["receipts"]) == 1
    assert client.get("/api/v1/commerce/purchase-orders/nope", headers=planner).status_code == 404

    hub = client.app.state.channel_hub
    hub.types["fake"] = fake_type()
    conn = hub.add("default", "fake", "Shop", {"shop": "s", "token": "good"})
    shop("s")["orders"] = [customer_order("1", "2026-11-28T10:00:00+00:00", "zoe@example.com", name="Zoe")]
    hub.sync("default", conn["id"], T0)
    assert client.get("/api/v1/commerce/customers", headers=planner).json()["customers"][0]["email"] == "zoe@example.com"
    masked = client.get("/api/v1/commerce/customers", headers=auditor).json()["customers"][0]
    assert masked["email"] == "z***@example.com" and masked["key"] == "z***@example.com"
    assert client.get("/api/v1/commerce/customers/zoe@example.com", headers=auditor).status_code == 403
    assert client.delete("/api/v1/commerce/customers/zoe@example.com", headers=planner).status_code == 403
    assert client.delete("/api/v1/commerce/customers/zoe@example.com", headers=admin).json()["orders_anonymised"] == 1

    client.put("/api/v1/admin/hub/products/erp", headers=admin, json={"enabled": False})
    assert client.get("/api/v1/commerce/items", headers=planner).status_code == 403
    assert client.post("/api/v1/commerce/items-import", headers=planner).status_code == 403
    assert client.get("/api/v1/commerce/customers", headers=planner).status_code == 200  # CRM still on
