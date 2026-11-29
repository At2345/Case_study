"""Trading Hub API: products for the app launcher and per-tenant product switches (admin)."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

from app.bi.tenancy import DEFAULT_TENANT
from app.hub.products import HubSettings
from app.models.enums import Role


class ProductSwitch(BaseModel):
    enabled: bool


def register(app: FastAPI, ctx: Dict[str, Any]) -> None:
    require, all_roles = ctx["require"], ctx["all_roles"]
    settings: HubSettings = ctx["hub_settings"]

    def tenant(user: Dict[str, str]) -> str:
        return user.get("tenant") or DEFAULT_TENANT

    @app.get("/api/v1/hub/products")
    def my_products(user=Depends(require(*all_roles))):
        """Products this user may open (enabled for the tenant and allowed for the role)."""
        return {"products": settings.for_user(tenant(user), user["role"]), "hub": "Trading Hub"}

    @app.get("/api/v1/admin/hub/products")
    def all_products(user=Depends(require(Role.ADMIN.value))):
        return {"products": settings.catalogue(tenant(user))}

    @app.put("/api/v1/admin/hub/products/{product_id}")
    def switch_product(product_id: str, body: ProductSwitch, user=Depends(require(Role.ADMIN.value))):
        try:
            settings.set_enabled(tenant(user), product_id, body.enabled)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc.args[0]))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"products": settings.catalogue(tenant(user))}
