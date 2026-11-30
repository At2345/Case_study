"""Phase E: catalogue families, variants, bulk edit, CSV; competitor pricing, ceilings, stock cover, promotion prices;
profit CM1/CM2/CM3 with cost model and ad spend."""
from datetime import timedelta

import httpx
import pytest

from app.channels.connectors.marketplaces import AmazonConnector
from tests.test_api import auth, env  # noqa: F401  (fixture reuse)
from tests.test_channels_hub import SHOPS, shop
from tests.test_commerce_orders_pricing import NOW, priced_type, recent, world  # noqa: F401

GOOD_GTIN = "4006381333931"


def test_families_variants_and_completeness(world):
    c, hub, amz, sho = world
    for conn, key in ((amz, "amz"), (sho, "own")):
        shop(key)["stock"] = {"YM-6": 3}
        hub.sync("acme", conn["id"], NOW)
    with pytest.raises(ValueError, match="variant axis"):
        c.catalogue.save_family("acme", {"name": "x", "variant_axes": ["size"]})
    with pytest.raises(ValueError, match="unique"):
        c.catalogue.save_family("acme", {"name": "x", "attributes": [{"code": "a", "label": "A"}, {"code": "a", "label": "B"}]})
    fam = c.catalogue.save_family("acme", {"name": "Mats", "variant_axes": ["thickness_mm"], "attributes": [
        {"code": "material", "label": "Material", "required_for": ["all"]},
        {"code": "thickness_mm", "label": "Thickness", "type": "number", "required_for": ["amazon"]}]})
    with pytest.raises(ValueError, match="family nope not found"):
        c.erp.upsert_item("acme", {"sku": "X", "name": "x", "family": "nope"})
    c.erp.upsert_item("acme", {"sku": "YM", "name": "Yoga mat family", "family": fam["id"]})
    full = {"name": "Yoga mat 6 mm rubber", "price": 30, "category": "sport", "brand": "Acme", "gtin": GOOD_GTIN,
            "images": ["https://img/1.jpg"], "description": "x" * 200, "family": fam["id"], "parent_sku": "YM"}
    c.erp.upsert_item("acme", {"sku": "YM-6", **full, "attributes": {"material": "rubber"}})
    with pytest.raises(ValueError, match="must be another existing item"):
        c.erp.upsert_item("acme", {"sku": "YM-9", "name": "x", "parent_sku": "YM-9"})
    with pytest.raises(ValueError, match="cannot itself be a variant"):
        c.erp.upsert_item("acme", {"sku": "YM-9", "name": "x", "parent_sku": "YM-6"})
    row = next(r for r in c.catalogue.products("acme") if r["sku"] == "YM-6")
    ready = {ch["name"]: ch["ready"] for ch in row["channels"]}
    assert ready == {"Amazon DE": False, "Own shop": True}  # Amazon needs the thickness
    assert "no Thickness" in next(ch for ch in row["channels"] if ch["name"] == "Amazon DE")["issues"]
    assert next(r for r in c.catalogue.products("acme") if r["sku"] == "YM")["variants"] == ["YM-6"]
    assert c.catalogue.products("acme", family=fam["id"], only_open=True)[0]["sku"] == "YM-6"  # not ready + selling first

    # bulk edit merges attributes and validates each item
    res = c.catalogue.bulk_update("acme", ["YM-6", "NOPE"], {"brand": "Asana"}, {"thickness_mm": 6})
    assert res["changed"] == ["YM-6"] and res["errors"][0]["sku"] == "NOPE"
    item = c.store.get("acme", "item", "YM-6")
    assert item["brand"] == "Asana" and item["attributes"] == {"material": "rubber", "thickness_mm": 6}
    with pytest.raises(ValueError, match="cannot bulk-edit"):
        c.catalogue.bulk_update("acme", ["YM-6"], {"sku": "Z"}, {})
    assert all(ch["ready"] for ch in next(r for r in c.catalogue.products("acme") if r["sku"] == "YM-6")["channels"])


def test_catalogue_csv_round_trip(world):
    c, hub, amz, sho = world
    c.erp.upsert_item("acme", {"sku": "A", "name": "Alpha", "price": 9.5, "attributes": {"colour": "red"}})
    text = c.catalogue.export_csv("acme")
    assert text.splitlines()[0].endswith("attr:colour") and "Alpha" in text
    result = c.catalogue.import_csv("acme", "﻿sku,name,price,parent_sku,attr:colour,attr:size\n"
                                            "A,,12,,blue,\nB-1,Beta small,,B,,S\nB,Beta,20,,,\nC,,,,,\n")
    assert result["created"] == 2 and result["updated"] == 1 and result["errors"][0]["error"] == "new items need a name"
    a = c.store.get("acme", "item", "A")
    assert a["name"] == "Alpha" and a["price"] == 12 and a["attributes"] == {"colour": "blue"}
    assert c.store.get("acme", "item", "B-1")["parent_sku"] == "B"  # parents are imported first
    with pytest.raises(ValueError, match="unknown columns"):
        c.catalogue.import_csv("acme", "sku,wat\nA,1\n")
    with pytest.raises(ValueError, match="including sku"):
        c.catalogue.import_csv("acme", "name\nx\n")


def test_competitor_pricing_ceiling_cover_and_promotions(world):
    c, hub, amz, sho = world
    shop("amz")["stock"] = {"MAT": 500, "MUG": 1}
    hub.sync("acme", amz["id"], NOW)
    c.erp.upsert_item("acme", {"sku": "MAT", "name": "Mat", "cost": 10, "category": "sport"})
    c.erp.upsert_item("acme", {"sku": "MUG", "name": "Mug", "cost": 2, "category": "kitchen"})
    c.pricing.save_rule("acme", {"name": "Beat", "strategy": "competitor", "undercut_pct": 0.02, "markup_pct": 1,
                                 "min_margin_pct": 0.2, "rounding": "none", "max_price": 25})
    # no competitor yet: falls back to cost plus
    p = {x["sku"]: x for x in c.pricing.proposals("acme")}
    assert p["MAT"]["price"] == round(10 * 2 / 0.85, 2) and "no competitor price: cost plus" in p["MAT"]["notes"]
    c.pricing.save_competitor_price("acme", {"sku": "MAT", "competitor": "ShopX", "price": 22.0})
    c.pricing.save_competitor_price("acme", {"sku": "MAT", "competitor": "Buy Box", "price": 21.0, "connection_id": amz["id"]})
    c.pricing.save_competitor_price("acme", {"sku": "MUG", "competitor": "Cheapo", "price": 1.0})
    with pytest.raises(ValueError):
        c.pricing.save_competitor_price("acme", {"sku": "MUG", "competitor": "x", "price": -1})
    p = {x["sku"]: x for x in c.pricing.proposals("acme")}
    assert p["MAT"]["competitor"] == {"name": "Buy Box", "price": 21.0} and p["MAT"]["price"] == 20.58  # channel-specific wins
    assert p["MUG"]["raised_to_floor"] is True and p["MUG"]["price"] == round(2 * 1.2 / 0.85, 2)  # never below the floor
    c.pricing.save_competitor_price("acme", {"sku": "MAT", "competitor": "Buy Box", "price": 40.0, "connection_id": amz["id"]})
    assert {x["sku"]: x for x in c.pricing.proposals("acme")}["MAT"]["price"] == 25.0  # capped by max_price

    # stock cover and promotion discounts need a forecast; fake one
    class FakeDemand:
        def forecast(self, tenant):
            return {"rows": [{"sku": "MAT", "method": "ses", "next_4w": 28}, {"sku": "MUG", "method": "ses", "next_4w": 28}]}

        def promotions(self, tenant):
            today = NOW.date()
            return [{"name": "Sport week", "start": (today - timedelta(days=1)).isoformat(), "end": (today + timedelta(days=1)).isoformat(),
                     "price_discount_pct": 0.1, "category": "sport", "skus": [], "connection_ids": []}]

    c.pricing.demand = FakeDemand()
    c.pricing.save_rule("acme", {"name": "Beat", "priority": 1, "strategy": "competitor", "undercut_pct": 0.02, "markup_pct": 1,
                                 "min_margin_pct": 0.2, "rounding": "none", "max_price": 25, "overstock_days": 90,
                                 "overstock_discount_pct": 0.1, "understock_days": 7, "understock_raise_pct": 0.05})
    p = {x["sku"]: x for x in c.pricing.proposals("acme")}
    mat = p["MAT"]  # 500 units / 1 per day = 500 days of cover -> -10%; promotion -10%; 40 x .98 x .9 x .9 = 31.75 -> capped 25
    assert mat["cover_days"] == 500 and any(n.startswith("overstock") for n in mat["notes"]) and "promotion Sport week -10%" in mat["notes"]
    assert mat["price"] == 25.0
    assert any(n.startswith("low cover") for n in p["MUG"]["notes"])  # 1 unit = 1 day of cover


def test_amazon_competitive_prices_parsing():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/o2/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        seen.update(dict(request.url.params))
        return httpx.Response(200, json={"payload": [
            {"status": "Success", "SellerSKU": "MAT", "Product": {"CompetitivePricing": {"CompetitivePrices": [
                {"CompetitivePriceId": "1", "belongsToRequester": False, "Price": {"LandedPrice": {"CurrencyCode": "EUR", "Amount": 21.5}}},
                {"CompetitivePriceId": "2", "Price": {"LandedPrice": {"CurrencyCode": "EUR", "Amount": 18.0}}}]}}},
            {"status": "ClientError", "SellerSKU": "BAD"}]})

    conn = AmazonConnector({"region": "eu", "marketplace_ids": "A1PA6795UKMFR9", "refresh_token": "r", "client_id": "i",
                            "client_secret": "s"}, httpx.Client(transport=httpx.MockTransport(handler)))
    out = conn.competitive_prices(["MAT", "BAD"])
    assert out == [{"sku": "MAT", "competitor": "Amazon Buy Box", "price": 21.5, "currency": "EUR", "ours": False}]
    assert seen == {"MarketplaceId": "A1PA6795UKMFR9", "Skus": "MAT,BAD", "ItemType": "Sku"}


def test_profit_cm_levels_and_ads(world):
    c, hub, amz, sho = world
    shop("own")["orders"] = [{**recent("S1", 30, country="FR", total=100.0), "lines": [{"sku": "MAT", "quantity": 2, "price": 40.0},
                                                                                        {"sku": "MUG", "quantity": 2, "price": 10.0}]}]
    shop("amz")["orders"] = [recent("A1", 20, total=50.0)]
    hub.sync("acme", sho["id"], NOW)
    hub.sync("acme", amz["id"], NOW)
    c.erp.upsert_item("acme", {"sku": "MAT", "name": "Mat", "cost": 10})
    c.erp.upsert_item("acme", {"sku": "MUG", "name": "Mug", "cost": 2})
    base = c.profit.margins("acme")
    assert base["totals"]["cm2"] == base["totals"]["cm1"] and any("not set yet" in w for w in base["warnings"])
    with pytest.raises(ValueError):
        c.profit.save_cost_model("acme", {"payment_fee_pct": 0.5})
    c.profit.save_cost_model("acme", {"shipping_per_order": 5, "shipping_by_country": {"fr": 8}, "packaging_per_order": 1,
                                      "payment_fee_pct": 0.02, "payment_fee_fixed": 0.3})
    day = NOW.date().isoformat()
    res = c.profit.import_ad_spend("acme", f"date,amount,channel,sku,campaign\n{day},6,Own shop,,Shopping\n{day},4,,MAT,SP\n"
                                           f"bad,1,,,\n{day},2,Nowhere,,\n")
    assert res["imported"] == 2 and len(res["errors"]) == 2 and res["total"] == 10
    m = {r["sku"]: r for r in c.profit.margins("acme")["rows"]}
    mat, mug = m["MAT"], m["MUG"]
    # S1: 100 revenue (MAT 80, MUG 20); FR shipping 8, packaging 1, payment 100*2%+0.3 = 2.3, split 80/20
    # MAT also has the Amazon order (DE: shipping 5, packaging 1; marketplaces include payment in their fee)
    assert mat["shipping"] == 6.4 + 5 and mug["shipping"] == 1.6 and mat["payment"] == 1.84 and mat["packaging"] == 1.8
    # ads: 6 own-shop spend split by revenue in the shop (80/20); 4 for MAT across MAT revenue (shop 80, amazon 50)
    assert mug["ads"] == 1.2 and mat["ads"] == round(4.8 + 4, 2)
    assert mat["cm1"] == round(130 - 50 * 0.15 - 80 * 0.02 - 30, 2)  # 3 mats x 10 cost; fees 15% amazon, 2% shop
    assert mat["cm3"] == round(mat["cm2"] - mat["ads"], 2) and mat["break_even_roas"] == round(130 / mat["cm2"], 2)
    assert m["MAT"]["roas"] == round(130 / 8.8, 2)


def test_phase_e_api(env):  # noqa: F811
    client, _, _ = env
    SHOPS.clear()
    admin, planner, auditor = auth(client, "root"), auth(client), auth(client, "ada")
    hub = client.app.state.channel_hub
    hub.types["shopify"] = priced_type("shopify")
    hub.add("default", "shopify", "Own shop", {"shop": "s", "token": "good"})
    fam = client.post("/api/v1/commerce/catalogue-families", headers=planner, json={"name": "Mats", "attributes": [
        {"code": "material", "label": "Material", "required_for": ["all"]}]})
    assert fam.status_code == 201
    assert client.get("/api/v1/commerce/catalogue-families", headers=auditor).json()["channel_types"][0] == "all"
    imp = client.post("/api/v1/commerce/catalogue-import", headers=planner, json={"csv": f"sku,name,family\nMAT,Mat,{fam.json()['id']}\n"})
    assert imp.json()["created"] == 1
    assert client.post("/api/v1/commerce/catalogue-import", headers=auditor, json={"csv": "sku\nX\n"}).status_code == 403
    assert client.post("/api/v1/commerce/catalogue-bulk", headers=planner, json={"skus": ["MAT"], "attributes": {"material": "cork"}}).json()["changed"] == ["MAT"]
    export = client.get("/api/v1/commerce/catalogue-export", headers=auditor)
    assert export.headers["content-type"].startswith("text/csv") and "cork" in export.text
    assert client.delete(f"/api/v1/commerce/catalogue-families/{fam.json()['id']}", headers=planner).status_code == 409

    assert client.post("/api/v1/commerce/pricing/competitors", headers=planner, json={"sku": "MAT", "competitor": "X", "price": 9}).status_code == 201
    assert client.post("/api/v1/commerce/pricing/competitors/import", headers=planner,
                       json={"csv": "sku,competitor,price\nMAT,Y,8.5\n"}).json()["saved"] == 1
    assert len(client.get("/api/v1/commerce/pricing/competitors", headers=auditor).json()["prices"]) == 2
    assert client.post("/api/v1/commerce/pricing/competitors/refresh", headers=planner).json() == {"fetched": 0, "errors": []}

    assert client.put("/api/v1/commerce/profit/costs", headers=planner, json={"shipping_per_order": 4}).status_code == 403
    assert client.put("/api/v1/commerce/profit/costs", headers=admin, json={"shipping_per_order": 4}).json()["shipping_per_order"] == 4
    ads = client.post("/api/v1/commerce/profit/ad-spend", headers=planner, json={"csv": f"date,amount\n{NOW.date().isoformat()},12\n"}).json()
    assert ads["imported"] == 1
    costs = client.get("/api/v1/commerce/profit/costs", headers=auditor).json()
    assert costs["cost_model"]["shipping_per_order"] == 4 and costs["ad_spend"][0]["amount"] == 12
    assert client.delete(f"/api/v1/commerce/profit/ad-spend/{costs['ad_spend'][0]['id']}", headers=planner).status_code == 200
