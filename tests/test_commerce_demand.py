"""Shop demand planning: methods, best fit, promotions, adjustments, new products, purchasing feed."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.commerce.demand import best_fit, holt_damped, moving_average, seasonal_naive, ses, units_over, wape, week_start
from tests.test_api import auth, env  # noqa: F401  (fixture reuse)
from tests.test_channels_hub import SHOPS, shop
from tests.test_commerce_orders_pricing import priced_type, world  # noqa: F401

TODAY = date(2026, 11, 25)  # a Wednesday


def weekly_orders(sku, units_per_week, weeks, prefix="o"):
    """One order per week on the Tuesday of each complete week before TODAY."""
    out = []
    for k, units in enumerate(units_per_week[-weeks:]):
        day = week_start(TODAY) - timedelta(weeks=weeks - k) + timedelta(days=1)
        at = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc).isoformat()
        if units:
            out.append({"external_id": f"{prefix}{sku}{k}", "status": "open", "created_at": at, "updated_at": at, "currency": "EUR",
                        "total": 10.0 * units, "country": "DE", "lines": [{"sku": sku, "quantity": units, "price": 10.0}]})
    return out


def test_methods_and_best_fit():
    flat = [10.0] * 20
    assert moving_average(flat, 3) == [10.0] * 3 and ses(flat, 2) == [10.0, 10.0]
    trend = [float(v) for v in range(1, 21)]
    assert holt_damped(trend, 4)[0] > 19 and holt_damped(trend, 4)[3] > holt_damped(trend, 4)[0]
    with pytest.raises(ValueError):
        seasonal_naive(flat, 4)
    season = [10.0 + (30 if k % 52 in (10, 11) else 0) for k in range(70)]
    assert seasonal_naive(season, 6)[0] == pytest.approx(10.0 + (30 if (70 - 52) % 52 in (10, 11) else 0), rel=0.5)
    assert wape([10, 10], [8, 12]) == 0.2 and wape([0, 0], [1, 1]) is None
    method, fc, err, scores = best_fit(trend, 4)
    assert method == "holt" and err is not None and set(scores) >= {"moving_average", "ses", "holt"}
    assert units_over([7, 14], 10) == 7 + 14 * 3 / 7 and units_over([7], 21) == 21 and units_over([], 5) == 0


def test_forecast_promotions_adjustments_and_new_products(world):
    c, hub, amz, sho = world
    c.erp.upsert_item("acme", {"sku": "MAT", "name": "Mat", "category": "sport"})
    c.erp.upsert_item("acme", {"sku": "NEW", "name": "New mat", "attributes": {"like_sku": "MAT", "like_factor": 0.5}})
    c.erp.upsert_item("acme", {"sku": "NONE", "name": "Nothing"})
    shop("amz")["orders"] = weekly_orders("MAT", [14] * 20, 20, "a")
    shop("own")["orders"] = weekly_orders("MAT", [7] * 20, 20, "s")
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for conn in (amz, sho):
        hub.store.update_connection("acme", conn["id"], cursor={"orders_since": since.isoformat()})
        hub.sync("acme", conn["id"], datetime(2026, 11, 25, tzinfo=timezone.utc))
    fc = {r["sku"]: r for r in c.demand.forecast("acme", TODAY)["rows"]}
    mat = fc["MAT"]
    assert mat["history_weeks"] == 20 and mat["forecast"][0] == pytest.approx(21, abs=0.5) and mat["wape"] == 0.0
    assert mat["channel_shares"] == {amz["id"]: pytest.approx(2 / 3, abs=0.01), sho["id"]: pytest.approx(1 / 3, abs=0.01)}
    assert fc["NEW"]["method"] == "like MAT" and fc["NEW"]["forecast"][0] == pytest.approx(10.5, abs=0.3)
    assert fc["NONE"]["method"] is None and "not enough history" in fc["NONE"]["note"]

    # a promotion on Amazon only (2/3 of MAT's units) for the whole next week: +50% x 2/3 = +33%
    nxt = week_start(TODAY) + timedelta(weeks=1)
    c.demand.save_promotion("acme", {"name": "Amazon deal", "start": nxt.isoformat(), "end": (nxt + timedelta(days=6)).isoformat(),
                                     "uplift_pct": 0.5, "skus": ["MAT"], "connection_ids": [amz["id"]]}, "danny")
    with pytest.raises(ValueError, match="ends before"):
        c.demand.save_promotion("acme", {"name": "x", "start": "2026-12-10", "end": "2026-12-01", "uplift_pct": 0.1, "skus": ["MAT"]}, "d")
    with pytest.raises(ValueError, match="SKUs or a category"):
        c.demand.save_promotion("acme", {"name": "x", "start": "2026-12-01", "end": "2026-12-02", "uplift_pct": 0.1}, "d")
    c.demand.adjust("acme", "MAT", 0.1, "danny", "trade show")
    mat = {r["sku"]: r for r in c.demand.forecast("acme", TODAY)["rows"]}["MAT"]
    assert mat["forecast"][1] == pytest.approx(21 * (1 + 0.5 * 2 / 3) * 1.1, abs=0.6) and mat["promotions"][1] == ["Amazon deal"]
    assert mat["forecast"][2] == pytest.approx(21 * 1.1, abs=0.5) and mat["adjustment"]["note"] == "trade show"
    with pytest.raises(ValueError):
        c.demand.adjust("acme", "MAT", 9, "danny")
    c.demand.adjust("acme", "MAT", 0, "danny")
    assert "MAT" not in c.demand.adjustments("acme")

    # purchasing uses the forecast (kits expanded) once there is enough history
    sup = c.erp.upsert_supplier("acme", {"name": "S", "lead_time_days": 7})
    c.erp.upsert_item("acme", {"sku": "MAT", "name": "Mat", "category": "sport", "supplier_id": sup["id"]})
    c.erp.upsert_item("acme", {"sku": "SET", "name": "Set", "components": [{"sku": "MAT", "quantity": 2}]})
    weekly = c.demand.component_weekly("acme", 8, TODAY)
    assert weekly["MAT"][2] == pytest.approx(21, abs=0.5)  # the kit has no history yet, so adds nothing
    row = {r["sku"]: r for r in c.purchasing.suggestions("acme")["suggestions"]}["MAT"]
    assert row["demand"] == "forecast" and "SET" not in {r["sku"] for r in c.purchasing.suggestions("acme")["suggestions"]}
    c.purchasing.save_settings("acme", {"demand_source": "history"})
    assert {r["sku"]: r for r in c.purchasing.suggestions("acme")["suggestions"]}["MAT"]["demand"] == "history"
    with pytest.raises(ValueError):
        c.purchasing.save_settings("acme", {"demand_source": "magic"})


def test_demand_api(env):  # noqa: F811
    client, _, _ = env
    SHOPS.clear()
    admin, planner, auditor = auth(client, "root"), auth(client), auth(client, "ada")
    hub = client.app.state.channel_hub
    hub.types["shopify"] = priced_type("shopify")
    conn = hub.add("default", "shopify", "Own shop", {"shop": "s", "token": "good"})
    client.post("/api/v1/commerce/items", headers=planner, json={"sku": "MAT", "name": "Mat"})
    rows = client.get("/api/v1/commerce/forecast", headers=auditor).json()["rows"]
    assert rows[0]["sku"] == "MAT" and len(rows[0]["forecast"]) == 13
    assert client.put("/api/v1/commerce/forecast/adjust", headers=auditor, json={"sku": "MAT", "pct": 0.1}).status_code == 403
    assert client.put("/api/v1/commerce/forecast/adjust", headers=planner, json={"sku": "MAT", "pct": "x"}).status_code == 422
    assert client.put("/api/v1/commerce/forecast/adjust", headers=planner, json={"sku": "MAT", "pct": 0.2}).json()["pct"] == 0.2
    promo = client.post("/api/v1/commerce/promotions", headers=planner, json={"name": "Deal", "start": "2026-12-01", "end": "2026-12-07",
                                                                              "uplift_pct": 0.3, "skus": ["MAT"], "connection_ids": [conn["id"]]})
    assert promo.status_code == 201
    assert client.get("/api/v1/commerce/promotions", headers=auditor).json()["promotions"][0]["name"] == "Deal"
    assert client.delete(f"/api/v1/commerce/promotions/{promo.json()['id']}", headers=planner).json() == {"deleted": promo.json()["id"]}
    client.put("/api/v1/admin/hub/products/planning", headers=admin, json={"enabled": False})
    assert client.get("/api/v1/commerce/forecast", headers=planner).status_code == 403
