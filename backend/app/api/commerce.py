"""Trading Hub commerce API: ERP, purchasing, CRM & service, orders, pricing, profit, catalogue, returns."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, ValidationError

from app.bi.tenancy import DEFAULT_TENANT
from app.channels.base import ChannelError
from app.commerce.catalogue import CHANNEL_TYPES
from app.commerce.crm import mask_email
from app.commerce.support import PLACEHOLDERS
from app.models.enums import Role


class PoRequest(BaseModel):
    supplier_id: str = Field(..., max_length=32)
    lines: List[Dict[str, Any]] = Field(..., min_length=1, max_length=500)
    note: Optional[str] = Field(None, max_length=500)


class ReceiveRequest(BaseModel):
    lines: List[Dict[str, Any]] = Field(..., min_length=1, max_length=500)
    add_to_connection: Optional[str] = Field(None, max_length=32)
    warehouse_id: Optional[str] = Field(None, max_length=32)


def register(app: FastAPI, ctx: Dict[str, Any]) -> None:
    require, all_roles = ctx["require"], ctx["all_roles"]
    write_roles, admin = (Role.PLANNER.value, Role.ADMIN.value), Role.ADMIN.value
    c = ctx["commerce"]

    def tenant(user: Dict[str, str]) -> str:
        return user.get("tenant") or DEFAULT_TENANT

    def call(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc.args[0]) if exc.args else "Not found")
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail="; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'value'}: {e['msg']}" for e in exc.errors()))
        except ChannelError as exc:
            raise HTTPException(status_code=502, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    def masked(user: Dict[str, str], row: Dict[str, Any]) -> Dict[str, Any]:
        """Auditors see customers without full e-mail addresses."""
        if user["role"] != "auditor":
            return row
        out = {**row, "email": mask_email(row.get("email"))}
        if "@" in out.get("key", ""):
            out["key"] = mask_email(out["key"])
        return out

    # ------------------------------------------------------------------ ERP: items, suppliers, receipts
    @app.get("/api/v1/commerce/items")
    def items(q: Optional[str] = Query(None, max_length=80), user=Depends(require(*all_roles))):
        return {"items": c.erp.items(tenant(user), q)}

    @app.post("/api/v1/commerce/items", status_code=201)
    def save_item(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.erp.upsert_item, tenant(user), body)

    @app.delete("/api/v1/commerce/items/{sku:path}")
    def delete_item(sku: str, user=Depends(require(*write_roles))):
        if not c.store.delete(tenant(user), "item", sku):
            raise HTTPException(status_code=404, detail=f"item {sku} not found")
        return {"deleted": sku}

    @app.post("/api/v1/commerce/items-import")
    def import_items(user=Depends(require(*write_roles))):
        """Create items for SKUs seen in channel stock or orders."""
        return {"created": c.erp.import_from_channels(tenant(user))}

    @app.get("/api/v1/commerce/suppliers")
    def suppliers(user=Depends(require(*all_roles))):
        return {"suppliers": c.erp.suppliers(tenant(user))}

    @app.post("/api/v1/commerce/suppliers", status_code=201)
    def save_supplier(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.erp.upsert_supplier, tenant(user), body)

    @app.get("/api/v1/commerce/receipts")
    def receipts(po_id: Optional[str] = Query(None, max_length=32), user=Depends(require(*all_roles))):
        return {"receipts": c.erp.receipts(tenant(user), po_id)}

    # ------------------------------------------------------------------ purchasing: purchase orders
    @app.get("/api/v1/commerce/purchase-orders")
    def purchase_orders(status: Optional[str] = Query(None, max_length=24), user=Depends(require(*all_roles))):
        return {"purchase_orders": c.erp.purchase_orders(tenant(user), status)}

    @app.post("/api/v1/commerce/purchase-orders", status_code=201)
    def create_po(body: PoRequest, user=Depends(require(*write_roles))):
        return call(c.erp.create_po, tenant(user), body.supplier_id, body.lines, user["username"], note=body.note)

    @app.get("/api/v1/commerce/purchase-orders/{po_id}")
    def get_po(po_id: str, user=Depends(require(*all_roles))):
        return call(c.store.get, tenant(user), "purchase_order", po_id)

    @app.post("/api/v1/commerce/purchase-orders/{po_id}/send")
    async def send_po(po_id: str, user=Depends(require(*write_roles))):
        return await run_in_threadpool(call, c.erp.send_po, tenant(user), po_id, user["username"])

    @app.post("/api/v1/commerce/purchase-orders/{po_id}/cancel")
    def cancel_po(po_id: str, user=Depends(require(*write_roles))):
        return call(c.erp.cancel_po, tenant(user), po_id, user["username"])

    @app.post("/api/v1/commerce/purchase-orders/{po_id}/receive")
    async def receive_po(po_id: str, body: ReceiveRequest, user=Depends(require(*write_roles))):
        return await run_in_threadpool(call, c.erp.receive, tenant(user), po_id, body.lines, user["username"],
                                       body.add_to_connection, body.warehouse_id)

    # ------------------------------------------------------------------ CRM: customers
    @app.get("/api/v1/commerce/customers")
    def customers(q: Optional[str] = Query(None, max_length=120), user=Depends(require(*all_roles))):
        return {"customers": [masked(user, r) for r in c.crm.customers(tenant(user), q)]}

    @app.get("/api/v1/commerce/customers-scored")
    async def customers_scored(segment: Optional[str] = Query(None, max_length=40), q: Optional[str] = Query(None, max_length=120),
                               user=Depends(require(*all_roles))):
        """Customers with RFM scores, segment, churn risk and expected 12-month value."""
        rows = await run_in_threadpool(c.insights.scored, tenant(user))
        needle = (q or "").lower()
        rows = [r for r in rows if (not segment or r["segment"] == segment)
                and (not needle or needle in r["key"] or needle in (r.get("name") or "").lower())]
        rows.sort(key=lambda r: -r["clv_12m"])
        return {"customers": [masked(user, r) for r in rows[:2000]]}

    @app.get("/api/v1/commerce/customers-segments")
    async def customer_segments(user=Depends(require(*all_roles))):
        return await run_in_threadpool(c.insights.segments, tenant(user))

    @app.put("/api/v1/commerce/customers/{key:path}/profile")
    def customer_profile(key: str, body: Dict[str, Any], user=Depends(require(*write_roles))):
        tags = body.get("tags") or []
        if not isinstance(tags, list):
            raise HTTPException(status_code=422, detail="tags must be a list")
        return call(c.insights.save_profile, tenant(user), key, tags, body.get("note"), user["username"])

    @app.get("/api/v1/commerce/customers/{key:path}")
    def customer(key: str, user=Depends(require(*all_roles))):
        if user["role"] == "auditor" and "@" in key:
            raise HTTPException(status_code=403, detail="auditors cannot look customers up by e-mail")
        return masked(user, call(c.insights.detail, tenant(user), key))

    @app.delete("/api/v1/commerce/customers/{key:path}")
    def erase_customer(key: str, user=Depends(require(admin))):
        """GDPR erasure: remove the customer's identity from orders and service cases (cannot be undone)."""
        return call(c.crm.erase, tenant(user), key)

    # ------------------------------------------------------------------ orders & fulfilment
    @app.get("/api/v1/commerce/orders")
    def order_inbox(status: Optional[str] = Query(None, pattern="^(new|on_hold|routed|shipped|cancelled)$"),
                    days: int = Query(60, ge=1, le=730), user=Depends(require(*all_roles))):
        return {"orders": c.orders.inbox(tenant(user), status, days)}

    @app.post("/api/v1/commerce/orders/{key:path}/route")
    async def route_order(key: str, body: Optional[Dict[str, Any]] = None, user=Depends(require(*write_roles))):
        wid = (body or {}).get("warehouse_id")
        return await run_in_threadpool(call, c.orders.route, tenant(user), key, user["username"], wid)

    @app.post("/api/v1/commerce/orders/{key:path}/ship")
    def ship_order(key: str, body: Optional[Dict[str, Any]] = None, user=Depends(require(*write_roles))):
        b = body or {}
        return call(c.orders.ship, tenant(user), key, user["username"], b.get("carrier"), b.get("tracking"))

    @app.post("/api/v1/commerce/orders/{key:path}/cancel")
    def cancel_order(key: str, user=Depends(require(*write_roles))):
        return call(c.orders.cancel, tenant(user), key, user["username"])

    @app.post("/api/v1/commerce/orders/{key:path}/release")
    async def release_order(key: str, user=Depends(require(*write_roles))):
        return await run_in_threadpool(call, c.orders.release, tenant(user), key, user["username"])

    @app.post("/api/v1/commerce/orders-batch")
    async def batch_orders(body: Dict[str, Any], user=Depends(require(*write_roles))):
        keys = body.get("keys") or []
        if not isinstance(keys, list) or not keys or len(keys) > 500:
            raise HTTPException(status_code=422, detail="keys must list 1 to 500 orders")
        return await run_in_threadpool(call, c.orders.batch, tenant(user), [str(k) for k in keys], str(body.get("action") or ""),
                                       user["username"], body.get("carrier"))

    @app.get("/api/v1/commerce/order-rules")
    def order_rules(user=Depends(require(*all_roles))):
        return {"rules": c.orders.rules(tenant(user))}

    @app.post("/api/v1/commerce/order-rules", status_code=201)
    def save_order_rule(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.orders.save_rule, tenant(user), body)

    @app.delete("/api/v1/commerce/order-rules/{rid}")
    def delete_order_rule(rid: str, user=Depends(require(*write_roles))):
        if not c.store.delete(tenant(user), "order_rule", rid):
            raise HTTPException(status_code=404, detail=f"order rule {rid} not found")
        return {"deleted": rid}

    @app.get("/api/v1/commerce/picklist")
    async def picklist(warehouse_id: str = Query(..., max_length=32), user=Depends(require(*all_roles))):
        return await run_in_threadpool(call, c.orders.picklist, tenant(user), warehouse_id)

    @app.post("/api/v1/commerce/packing-slips")
    def packing_slips(body: Dict[str, Any], user=Depends(require(*all_roles))):
        keys = body.get("keys") or []
        if not isinstance(keys, list) or not keys:
            raise HTTPException(status_code=422, detail="keys must list the orders")
        return {"slips": [masked(user, s) for s in call(c.orders.packing_slips, tenant(user), [str(k) for k in keys])]}

    @app.get("/api/v1/commerce/warehouses")
    def warehouses(user=Depends(require(*all_roles))):
        return {"warehouses": c.orders.warehouses(tenant(user)), "routing": c.orders.routing(tenant(user))}

    @app.post("/api/v1/commerce/warehouses", status_code=201)
    def save_warehouse(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.orders.save_warehouse, tenant(user), body)

    @app.put("/api/v1/commerce/routing")
    def save_routing(body: Dict[str, Any], user=Depends(require(admin))):
        return call(c.orders.save_routing, tenant(user), body)

    # ------------------------------------------------------------------ pricing
    @app.get("/api/v1/commerce/pricing/rules")
    def price_rules(user=Depends(require(*all_roles))):
        return {"rules": c.pricing.rules(tenant(user)), "fees": c.pricing.fees(tenant(user))}

    @app.post("/api/v1/commerce/pricing/rules", status_code=201)
    def save_price_rule(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.pricing.save_rule, tenant(user), body)

    @app.delete("/api/v1/commerce/pricing/rules/{rule_id}")
    def delete_price_rule(rule_id: str, user=Depends(require(*write_roles))):
        if not c.store.delete(tenant(user), "price_rule", rule_id):
            raise HTTPException(status_code=404, detail=f"price rule {rule_id} not found")
        return {"deleted": rule_id}

    @app.put("/api/v1/commerce/pricing/fees")
    def save_fees(body: Dict[str, float], user=Depends(require(admin))):
        return {"fees": call(c.pricing.save_fees, tenant(user), body)}

    @app.get("/api/v1/commerce/pricing/proposals")
    def price_proposals(user=Depends(require(*all_roles))):
        return {"proposals": c.pricing.proposals(tenant(user))}

    @app.post("/api/v1/commerce/pricing/apply")
    async def apply_prices(body: Optional[Dict[str, Any]] = None, user=Depends(require(*write_roles))):
        keys = (body or {}).get("keys")
        return await run_in_threadpool(call, c.pricing.apply, tenant(user), user["username"], keys)

    @app.get("/api/v1/commerce/pricing/competitors")
    def competitor_prices(user=Depends(require(*all_roles))):
        return {"prices": c.pricing.competitor_prices(tenant(user))}

    @app.post("/api/v1/commerce/pricing/competitors", status_code=201)
    def save_competitor_price(body: Dict[str, Any], user=Depends(require(*write_roles))):
        try:
            return call(c.pricing.save_competitor_price, tenant(user), body)
        except (TypeError,):
            raise HTTPException(status_code=422, detail="price must be a number")

    @app.post("/api/v1/commerce/pricing/competitors/import")
    def import_competitor_prices(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.pricing.import_competitor_csv, tenant(user), str(body.get("csv") or ""))

    @app.post("/api/v1/commerce/pricing/competitors/refresh")
    async def refresh_competitor_prices(user=Depends(require(*write_roles))):
        """Fetch competitor prices from channels that offer them (Amazon Buy Box via SP-API, demo channels)."""
        return await run_in_threadpool(call, c.pricing.refresh_competitors, tenant(user))

    @app.get("/api/v1/commerce/pricing/consistency")
    def price_consistency(threshold: float = Query(0.10, ge=0, le=5), user=Depends(require(*all_roles))):
        return {"skus": c.pricing.consistency(tenant(user), threshold)}

    # ------------------------------------------------------------------ purchasing
    @app.get("/api/v1/commerce/reorder")
    def reorder(user=Depends(require(*all_roles))):
        return c.purchasing.suggestions(tenant(user))

    @app.put("/api/v1/commerce/reorder/settings")
    def reorder_settings(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.purchasing.save_settings, tenant(user), body)

    @app.post("/api/v1/commerce/reorder/purchase-orders", status_code=201)
    def reorder_pos(body: Optional[Dict[str, Any]] = None, user=Depends(require(*write_roles))):
        """Draft one purchase order per supplier from the suggestions (review and send them afterwards)."""
        return {"purchase_orders": call(c.purchasing.create_pos, tenant(user), user["username"], (body or {}).get("skus"))}

    @app.get("/api/v1/commerce/reorder/scorecards")
    def scorecards(user=Depends(require(*all_roles))):
        return {"suppliers": c.purchasing.scorecards(tenant(user))}

    # ------------------------------------------------------------------ profit
    @app.get("/api/v1/commerce/profit")
    def profit(days: int = Query(30, ge=1, le=730), group_by: str = Query("sku", pattern="^(sku|channel|sku_channel)$"),
               user=Depends(require(*all_roles))):
        return call(c.profit.margins, tenant(user), days, group_by)

    @app.get("/api/v1/commerce/profit/costs")
    def profit_costs(user=Depends(require(*all_roles))):
        return {"cost_model": c.profit.cost_model(tenant(user)), "ad_spend": c.profit.ad_spend(tenant(user))}

    @app.put("/api/v1/commerce/profit/costs")
    def save_profit_costs(body: Dict[str, Any], user=Depends(require(admin))):
        return call(c.profit.save_cost_model, tenant(user), body)

    @app.post("/api/v1/commerce/profit/ad-spend")
    def import_ad_spend(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.profit.import_ad_spend, tenant(user), str(body.get("csv") or ""))

    @app.delete("/api/v1/commerce/profit/ad-spend/{aid}")
    def delete_ad_spend(aid: str, user=Depends(require(*write_roles))):
        if not c.store.delete(tenant(user), "ad_spend", aid):
            raise HTTPException(status_code=404, detail=f"ad spend {aid} not found")
        return {"deleted": aid}

    # ------------------------------------------------------------------ catalogue
    @app.get("/api/v1/commerce/catalogue")
    def catalogue(q: Optional[str] = Query(None, max_length=80), family: Optional[str] = Query(None, max_length=32),
                  open_only: bool = Query(False), user=Depends(require(*all_roles))):
        return {"products": c.catalogue.products(tenant(user), q, family, open_only)}

    @app.get("/api/v1/commerce/catalogue-families")
    def catalogue_families(user=Depends(require(*all_roles))):
        return {"families": c.catalogue.families(tenant(user)), "channel_types": list(CHANNEL_TYPES)}

    @app.post("/api/v1/commerce/catalogue-families", status_code=201)
    def save_catalogue_family(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.catalogue.save_family, tenant(user), body)

    @app.delete("/api/v1/commerce/catalogue-families/{fid}")
    def delete_catalogue_family(fid: str, user=Depends(require(*write_roles))):
        if c.store.list(tenant(user), "item", lambda d: d.get("family") == fid, limit=1):
            raise HTTPException(status_code=409, detail="items still use this family; move them first")
        if not c.store.delete(tenant(user), "family", fid):
            raise HTTPException(status_code=404, detail=f"family {fid} not found")
        return {"deleted": fid}

    @app.post("/api/v1/commerce/catalogue-bulk")
    def catalogue_bulk(body: Dict[str, Any], user=Depends(require(*write_roles))):
        skus = body.get("skus") or []
        if not isinstance(skus, list) or not skus:
            raise HTTPException(status_code=422, detail="skus must list the items to change")
        return call(c.catalogue.bulk_update, tenant(user), [str(s) for s in skus], body.get("fields") or {}, body.get("attributes") or {})

    @app.get("/api/v1/commerce/catalogue-export")
    def catalogue_export(user=Depends(require(*all_roles))):
        from fastapi.responses import Response
        return Response(content="\ufeff" + c.catalogue.export_csv(tenant(user)), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="catalogue.csv"'})

    @app.post("/api/v1/commerce/catalogue-import")
    def catalogue_import(body: Dict[str, Any], user=Depends(require(*write_roles))):
        text = body.get("csv") or ""
        if not isinstance(text, str) or not text.strip() or len(text) > 20_000_000:
            raise HTTPException(status_code=422, detail="csv must be the file's text (up to 20 MB)")
        return call(c.catalogue.import_csv, tenant(user), text)

    @app.post("/api/v1/commerce/catalogue/{sku:path}/draft-description")
    async def draft_description(sku: str, body: Optional[Dict[str, Any]] = None, user=Depends(require(*write_roles))):
        """Draft only; the local model may take a while, so it runs off the event loop."""
        lang = str((body or {}).get("language") or "en")[:12]
        return await run_in_threadpool(call, c.catalogue.draft_description, tenant(user), sku, lang)

    @app.put("/api/v1/commerce/catalogue/{sku:path}/description")
    def save_description(sku: str, body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.catalogue.save_description, tenant(user), sku, str(body.get("text") or ""))

    # ------------------------------------------------------------------ returns
    @app.get("/api/v1/commerce/returns")
    def returns(status: Optional[str] = Query(None, pattern="^(requested|received|graded|closed)$"), user=Depends(require(*all_roles))):
        return {"returns": c.returns.list(tenant(user), status)}

    @app.post("/api/v1/commerce/returns", status_code=201)
    def register_return(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.returns.register, tenant(user), body, user["username"])

    @app.get("/api/v1/commerce/returns-summary")
    def returns_summary(days: int = Query(90, ge=1, le=730), user=Depends(require(*all_roles))):
        return c.returns.summary(tenant(user), days)

    @app.post("/api/v1/commerce/returns/{rid}/receive")
    def receive_return(rid: str, user=Depends(require(*write_roles))):
        return call(c.returns.receive, tenant(user), rid, user["username"])

    # return portal: policy (admin) and the public pages customers use
    from app.commerce.portal import ReturnPortal
    portal = ReturnPortal(c)
    hits: Dict[str, List[float]] = {}

    def throttle(request: Request, limit: int = 20) -> None:
        import time
        ip = request.client.host if request.client else "?"
        now = time.monotonic()
        recent = [t for t in hits.get(ip, []) if now - t < 60]
        if len(recent) >= limit:
            raise HTTPException(status_code=429, detail="Too many attempts; please wait a minute.")
        hits[ip] = recent + [now]
        if len(hits) > 10_000:
            hits.clear()

    def portal_call(token: str, fn, *args):
        tenant_id, _ = call(portal.tenant_for, token)
        settings = getattr(app.state, "hub_settings", None)
        if settings is not None and "returns" in settings.disabled(tenant_id):
            raise HTTPException(status_code=404, detail="unknown return portal")
        return call(fn, token, *args)

    @app.get("/api/v1/commerce/returns-policy")
    def return_policy(user=Depends(require(*all_roles))):
        p = portal.policy(tenant(user))
        return p if user["role"] == "admin" else {k: v for k, v in p.items() if k != "token"}

    @app.put("/api/v1/commerce/returns-policy")
    def save_return_policy(body: Dict[str, Any], user=Depends(require(admin))):
        return call(portal.save_policy, tenant(user), body)

    @app.post("/api/v1/commerce/returns-policy/rotate")
    def rotate_return_portal(user=Depends(require(admin))):
        """New portal link; the old one stops working."""
        return portal.rotate(tenant(user))

    @app.get("/api/v1/public/returns/{token}")
    def portal_info(token: str, request: Request):
        throttle(request, 60)
        return portal_call(token, portal.info)

    @app.post("/api/v1/public/returns/{token}/lookup")
    def portal_lookup(token: str, body: Dict[str, Any], request: Request):
        throttle(request)
        return portal_call(token, portal.lookup, str(body.get("order_number") or "")[:60], str(body.get("email") or "")[:200])

    @app.post("/api/v1/public/returns/{token}/request", status_code=201)
    def portal_request(token: str, body: Dict[str, Any], request: Request):
        throttle(request)
        lines = body.get("lines") or []
        if not isinstance(lines, list) or len(lines) > 50:
            raise HTTPException(status_code=422, detail="lines must list up to 50 items")
        return portal_call(token, portal.request, str(body.get("order_number") or "")[:60], str(body.get("email") or "")[:200],
                           lines, str(body.get("resolution") or ""), body.get("exchange_sku"), body.get("comment"))

    @app.post("/api/v1/commerce/returns/{rid}/grade")
    def grade_return(rid: str, body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.returns.grade, tenant(user), rid, str(body.get("grade") or ""), user["username"])

    @app.post("/api/v1/commerce/returns/{rid}/close")
    async def close_return(rid: str, body: Optional[Dict[str, Any]] = None, user=Depends(require(*write_roles))):
        b = body or {}
        return await run_in_threadpool(call, c.returns.close, tenant(user), rid, user["username"], b.get("disposition"),
                                       b.get("restock_connection"), b.get("restock_warehouse"))

    # ------------------------------------------------------------------ service inbox (CRM)
    @app.get("/api/v1/commerce/cases")
    def cases(status: Optional[str] = Query(None, pattern="^(open|waiting|closed)$"), user=Depends(require(*all_roles))):
        rows = c.support.cases(tenant(user), status)
        if user["role"] == "auditor":
            rows = [{**r, "customer_email": mask_email(r.get("customer_email")),
                     "customer_key": mask_email(r["customer_key"]) if "@" in (r.get("customer_key") or "") else r.get("customer_key")}
                    for r in rows]
        return {"cases": rows}

    @app.post("/api/v1/commerce/cases", status_code=201)
    def open_case(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.support.open, tenant(user), body, user["username"])

    @app.get("/api/v1/commerce/cases-settings")
    def case_settings(user=Depends(require(*all_roles))):
        return c.support.settings(tenant(user))

    @app.put("/api/v1/commerce/cases-settings")
    def save_case_settings(body: Dict[str, Any], user=Depends(require(admin))):
        return call(c.support.save_settings, tenant(user), body)

    @app.get("/api/v1/commerce/cases-macros")
    def case_macros(user=Depends(require(*all_roles))):
        return {"macros": c.support.macros(tenant(user)), "placeholders": list(PLACEHOLDERS)}

    @app.post("/api/v1/commerce/cases-macros", status_code=201)
    def save_case_macro(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.support.save_macro, tenant(user), body)

    @app.delete("/api/v1/commerce/cases-macros/{mid}")
    def delete_case_macro(mid: str, user=Depends(require(*write_roles))):
        if not c.store.delete(tenant(user), "macro", mid):
            raise HTTPException(status_code=404, detail=f"macro {mid} not found")
        return {"deleted": mid}

    @app.post("/api/v1/commerce/cases/{cid}/macro/{mid}")
    def apply_case_macro(cid: str, mid: str, user=Depends(require(*write_roles))):
        """Fill a saved reply with the case's order details (not sent: the user reviews and approves it)."""
        return call(c.support.render_macro, tenant(user), cid, mid)

    @app.post("/api/v1/commerce/cases/{cid}/action")
    async def case_action(cid: str, body: Dict[str, Any], user=Depends(require(*write_roles))):
        return await run_in_threadpool(call, c.support.action, tenant(user), cid, str(body.get("action") or ""), user["username"],
                                       body.get("sku"))

    @app.post("/api/v1/commerce/cases/{cid}/messages")
    def case_message(cid: str, body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.support.add_message, tenant(user), cid, str(body.get("text") or ""))

    @app.post("/api/v1/commerce/cases/{cid}/draft")
    async def draft_reply(cid: str, user=Depends(require(*write_roles))):
        return await run_in_threadpool(call, c.support.draft_reply, tenant(user), cid)

    @app.post("/api/v1/commerce/cases/{cid}/reply")
    async def reply_case(cid: str, body: Dict[str, Any], user=Depends(require(*write_roles))):
        text = str(body.get("text") or "").strip()
        if not text:
            raise HTTPException(status_code=422, detail="reply text is empty")
        return await run_in_threadpool(call, c.support.reply, tenant(user), cid, text, user["username"])

    @app.post("/api/v1/commerce/cases/{cid}/close")
    def close_case(cid: str, user=Depends(require(*write_roles))):
        return call(c.support.close, tenant(user), cid, user["username"])

    # ------------------------------------------------------------------ demo workspace and planning bridge
    from app.commerce.demo import DemoWorkspace
    demo = DemoWorkspace(c, c.hub)

    @app.get("/api/v1/admin/demo")
    def demo_status(user=Depends(require(*all_roles))):
        return demo.status(tenant(user))

    @app.post("/api/v1/admin/demo", status_code=201)
    async def demo_load(user=Depends(require(admin))):
        """Load a sample company (simulated channels, six months of sales, POs, returns, cases)."""
        return await run_in_threadpool(call, demo.load, tenant(user), user["username"])

    @app.delete("/api/v1/admin/demo")
    def demo_remove(user=Depends(require(admin))):
        return call(demo.remove, tenant(user))

    @app.post("/api/v1/commerce/items-from-planning")
    def items_from_planning(user=Depends(require(*write_roles))):
        """Create an item for every product in the S&OP planning data that the item master lacks."""
        svc = ctx.get("planning", lambda: None)()
        if svc is None:
            raise HTTPException(status_code=409, detail="no planning data is loaded")
        t = svc.triage
        created = 0
        for pid, grp in t.groupby("product_id"):
            sku = f"PLN-{pid}"
            if c.store.find(tenant(user), "item", sku):
                continue
            price = grp["sales_price"].dropna()
            c.erp.upsert_item(tenant(user), {
                "sku": sku, "name": f"Planning product {pid}", "category": str(grp["abc_category"].iloc[0]),
                "price": round(float(price.iloc[0]), 2) if len(price) else None,
                "attributes": {"planning_product_id": str(pid), "planning_channels": sorted(map(str, grp["channel"].unique()))}})
            created += 1
        return {"created": created}

    # ------------------------------------------------------------------ inventory (stock ledger)
    inv = c.inventory

    @app.get("/api/v1/commerce/stock")
    async def stock_levels(warehouse_id: Optional[str] = Query(None, max_length=32), user=Depends(require(*all_roles))):
        return await run_in_threadpool(inv.levels, tenant(user), warehouse_id)

    @app.get("/api/v1/commerce/stock/moves")
    def stock_moves(sku: Optional[str] = Query(None, max_length=80), warehouse_id: Optional[str] = Query(None, max_length=32),
                    type: Optional[str] = Query(None, max_length=20), limit: int = Query(500, ge=1, le=5000),
                    user=Depends(require(*all_roles))):
        return {"moves": inv.movements(tenant(user), sku, warehouse_id, type, limit)}

    @app.post("/api/v1/commerce/stock/adjust", status_code=201)
    def stock_adjust(body: Dict[str, Any], user=Depends(require(*write_roles))):
        try:
            qty = float(body.get("quantity"))
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="quantity must be a number")
        return call(inv.adjust, tenant(user), str(body.get("sku") or ""), str(body.get("warehouse_id") or ""), qty,
                    user["username"], body.get("note"))

    @app.post("/api/v1/commerce/stock/count", status_code=201)
    def stock_count(body: Dict[str, Any], user=Depends(require(*write_roles))):
        counts = body.get("counts") or []
        if not isinstance(counts, list) or not counts or len(counts) > 5000:
            raise HTTPException(status_code=422, detail="counts must list 1 to 5000 {sku, counted}")
        return call(inv.count, tenant(user), str(body.get("warehouse_id") or ""), counts, user["username"])

    @app.post("/api/v1/commerce/stock/transfer", status_code=201)
    def stock_transfer(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return {"moves": call(inv.transfer, tenant(user), str(body.get("sku") or ""), str(body.get("from_warehouse_id") or ""),
                              str(body.get("to_warehouse_id") or ""), float(body.get("quantity") or 0), user["username"])}

    @app.post("/api/v1/commerce/stock/opening")
    def stock_opening(body: Dict[str, Any], user=Depends(require(*write_roles))):
        """Start the ledger: channel stock becomes the opening balance of one warehouse."""
        return call(inv.opening_from_channels, tenant(user), str(body.get("warehouse_id") or ""), user["username"])

    @app.post("/api/v1/commerce/stock/publish")
    async def stock_publish(body: Optional[Dict[str, Any]] = None, user=Depends(require(*write_roles))):
        """Write available stock to the channels (kits included)."""
        return await run_in_threadpool(call, inv.publish, tenant(user), user["username"], (body or {}).get("connection_ids"))

    # ------------------------------------------------------------------ shop demand planning
    @app.get("/api/v1/commerce/forecast")
    async def demand_forecast(user=Depends(require(*all_roles))):
        return await run_in_threadpool(call, c.demand.forecast, tenant(user))

    @app.put("/api/v1/commerce/forecast/adjust")
    def demand_adjust(body: Dict[str, Any], user=Depends(require(*write_roles))):
        try:
            pct = float(body.get("pct"))
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="pct must be a number (0.1 = +10%)")
        return call(c.demand.adjust, tenant(user), str(body.get("sku") or ""), pct, user["username"], body.get("note"))

    @app.get("/api/v1/commerce/promotions")
    def promotions(user=Depends(require(*all_roles))):
        return {"promotions": c.demand.promotions(tenant(user))}

    @app.post("/api/v1/commerce/promotions", status_code=201)
    def save_promotion(body: Dict[str, Any], user=Depends(require(*write_roles))):
        return call(c.demand.save_promotion, tenant(user), body, user["username"])

    @app.delete("/api/v1/commerce/promotions/{pid}")
    def delete_promotion(pid: str, user=Depends(require(*write_roles))):
        if not c.store.delete(tenant(user), "promotion", pid):
            raise HTTPException(status_code=404, detail=f"promotion {pid} not found")
        return {"deleted": pid}

    # ------------------------------------------------------------------ overviews and hub search
    from app.commerce.overview import Overview
    overview = Overview(c, c.hub)

    @app.get("/api/v1/commerce/overview/{product}")
    async def product_overview(product: str, user=Depends(require(*all_roles))):
        return await run_in_threadpool(call, overview.get, tenant(user), product)

    @app.get("/api/v1/hub/search")
    def hub_search(q: str = Query(..., min_length=2, max_length=80), user=Depends(require(*all_roles))):
        """Search items, orders, customers, purchase orders and cases the user's products can show."""
        t, needle = tenant(user), q.strip().lower()
        settings = getattr(app.state, "hub_settings", None)
        ok = (lambda pid: settings.allowed(t, user["role"], pid)) if settings else (lambda pid: True)
        out: List[Dict[str, Any]] = []
        if ok("erp"):
            out += [{"type": "item", "title": f"{i['sku']} · {i['name']}", "link": "/erp/items"}
                    for i in c.erp.items(t, needle)[:8]]
        if ok("orders"):
            out += [{"type": "order", "title": f"Order {o['external_id']} · {o['total']} {o['currency']} · {o['status']}",
                     "link": "/orders/inbox"} for o in c.orders.inbox(t, days=730) if needle in str(o["external_id"]).lower()][:8]
        if ok("purchasing"):
            out += [{"type": "purchase_order", "title": f"{p['number']} · {p['supplier_name']} · {p['status']}", "link": "/purchasing/orders"}
                    for p in c.erp.purchase_orders(t) if needle in p["number"].lower() or needle in p["supplier_name"].lower()][:8]
        if ok("crm"):
            if user["role"] != "auditor" or "@" not in needle:
                out += [{"type": "customer", "title": f"{r.get('name') or '—'} · {masked(user, r).get('email') or ''}", "link": "/crm/customers"}
                        for r in c.crm.customers(t, needle, limit=8)]
            out += [{"type": "case", "title": f"Case: {k['subject']} ({k['status']})", "link": "/crm/service"}
                    for k in c.support.cases(t) if needle in k["subject"].lower()][:5]
        return {"results": out[:40]}

    for extra in ctx.get("extensions", []):  # later products add their routes here
        extra(app, ctx, tenant, call, masked)
