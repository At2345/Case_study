"""Trading Hub product registry and per-tenant product switches.

Every product is opened from the app launcher. A tenant can switch products off (Admin cannot be switched
off); roles decide who may open a product. The frontend shows the intersection of what the backend
allows and what it has screens for.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Tuple

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from app.db.schema import hub_disabled_products
from app.db.tenants import ensure_tenant

ALL = ("planner", "admin", "auditor")
TENANT_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    group: str
    description: str
    roles: Tuple[str, ...] = ALL
    can_disable: bool = True


PRODUCTS: Tuple[Product, ...] = (
    Product("planning", "Demand Planning", "plan", "Forecast, exception review, scenarios and the consensus plan (S&OP)."),
    Product("bi", "BI & Analytics", "plan", "Dashboards, KPI tree and questions on your data."),
    Product("purchasing", "Purchasing", "supply", "Reorder suggestions, purchase orders and supplier scorecards."),
    Product("erp", "ERP", "supply", "Item master, suppliers, purchase order book and goods receipts."),
    Product("channels", "Channels", "sell", "Marketplaces, shops and EDI partners through their own APIs."),
    Product("orders", "Orders & Fulfilment", "sell", "One order inbox for every channel, routed to your warehouses."),
    Product("pricing", "Pricing", "sell", "Price rules with margin floors and consistency across channels."),
    Product("catalogue", "Catalogue", "sell", "Product content, GTIN checks and AI-written descriptions."),
    Product("crm", "CRM & Service", "customers", "Customers across channels and a service inbox with AI replies."),
    Product("returns", "Returns & Recovery", "customers", "Returns grading and lawful disposition (no destruction)."),
    Product("profit", "Profit", "finance", "Margin per SKU and channel after fees and returns."),
    Product("cover", "Overstock Cover", "finance", "Quotes, pilot policies, recovery lots and experience rating."),
    Product("automate", "Automate", "platform", "Playbooks, templates, drafting and agents."),
    Product("audit", "Audit & Compliance", "platform", "Decision ledgers, FVA and verification."),
    Product("operations", "Operations Center", "platform", "Pipeline runs, schedules and system health."),
    Product("admin", "Admin", "platform", "Products, API keys, sharing and integrations.", roles=("admin",),
            can_disable=False),
)
BY_ID = {p.id: p for p in PRODUCTS}

# API path prefixes owned by a product: requests are refused when the product is switched off for the tenant.
PATH_PRODUCTS: Tuple[Tuple[str, str], ...] = (
    ("/api/v1/channels", "channels"),
    ("/api/v1/cover", "cover"),
    ("/api/v1/bi", "bi"),
    ("/api/v1/workflows", "automate"),
    ("/api/v1/workflow-runs", "automate"),
    ("/api/v1/agents", "automate"),
    ("/api/v1/commerce/items", "erp"),
    ("/api/v1/commerce/receipts", "erp"),
    ("/api/v1/commerce/suppliers", "erp"),
    ("/api/v1/commerce/purchase-orders", "purchasing"),
    ("/api/v1/commerce/reorder", "purchasing"),
    ("/api/v1/commerce/customers", "crm"),
    ("/api/v1/commerce/cases", "crm"),
    ("/api/v1/commerce/stock", "erp"),
    ("/api/v1/commerce/order-rules", "orders"),
    ("/api/v1/commerce/picklist", "orders"),
    ("/api/v1/commerce/packing-slips", "orders"),
    ("/api/v1/commerce/forecast", "planning"),
    ("/api/v1/commerce/promotions", "planning"),
    ("/api/v1/commerce/overview/channels", "channels"),
    ("/api/v1/commerce/overview/erp", "erp"),
    ("/api/v1/commerce/overview/purchasing", "purchasing"),
    ("/api/v1/commerce/overview/orders", "orders"),
    ("/api/v1/commerce/overview/pricing", "pricing"),
    ("/api/v1/commerce/overview/catalogue", "catalogue"),
    ("/api/v1/commerce/overview/crm", "crm"),
    ("/api/v1/commerce/overview/returns", "returns"),
    ("/api/v1/commerce/overview/profit", "profit"),
    ("/api/v1/commerce/orders", "orders"),
    ("/api/v1/commerce/warehouses", "orders"),
    ("/api/v1/commerce/routing", "orders"),
    ("/api/v1/commerce/pricing", "pricing"),
    ("/api/v1/commerce/profit", "profit"),
    ("/api/v1/commerce/catalogue", "catalogue"),
    ("/api/v1/commerce/returns", "returns"),
)


def product_for_path(path: str) -> str | None:
    if path.startswith("/api/v1/channels/webhooks/"):
        return None  # signed webhooks have no user; the connection itself is checked
    for prefix, product in PATH_PRODUCTS:
        if path == prefix or path.startswith(prefix + "/") or path.startswith(prefix + "-"):
            return product
    return None


class HubSettings:
    """Per-tenant product switches: a row in `hub_disabled_products` means the product is off."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @staticmethod
    def _check(tenant: str) -> str:
        if not TENANT_RE.match(tenant or ""):
            raise ValueError("invalid tenant id")
        return tenant

    def disabled(self, tenant: str) -> List[str]:
        t = hub_disabled_products
        with self.engine.connect() as conn:
            ids = conn.execute(select(t.c.product_id).where(t.c.tenant_id == self._check(tenant))).scalars().all()
        return sorted(p for p in ids if p in BY_ID)

    def set_enabled(self, tenant: str, product_id: str, enabled: bool) -> List[str]:
        product = BY_ID.get(product_id)
        if product is None:
            raise KeyError(f"product {product_id} not found")
        if not enabled and not product.can_disable:
            raise ValueError(f"{product.name} cannot be switched off")
        t = hub_disabled_products
        tenant = self._check(tenant)
        with self.engine.begin() as conn:
            if enabled:
                conn.execute(delete(t).where(t.c.tenant_id == tenant, t.c.product_id == product_id))
            else:
                conn.execute(insert(t).values(tenant_id=ensure_tenant(conn, tenant), product_id=product_id)
                             .on_conflict_do_nothing())
        return self.disabled(tenant)

    def catalogue(self, tenant: str) -> List[Dict[str, Any]]:
        off = set(self.disabled(tenant))
        return [{**asdict(p), "roles": list(p.roles), "enabled": p.id not in off} for p in PRODUCTS]

    def for_user(self, tenant: str, role: str) -> List[Dict[str, Any]]:
        return [p for p in self.catalogue(tenant) if p["enabled"] and role in p["roles"]]

    def allowed(self, tenant: str, role: str, product_id: str) -> bool:
        return any(p["id"] == product_id for p in self.for_user(tenant, role))
