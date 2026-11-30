"""ERP-lite: item master, suppliers, purchase order book and goods receipts.

Purchase orders go to EDI suppliers through the Channel Hub (X12 850); partner documents update them
(855 acknowledgment, 856 ship notice, 810 invoice). Receiving can add the units to a channel's stock.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.commerce.store import CommerceStore, new_id, now_iso

SKU = r"^[A-Za-z0-9][A-Za-z0-9._\-/]{0,79}$"
PO_STATUSES = ("draft", "sent", "acknowledged", "shipped", "partially_received", "received", "cancelled", "rejected")


def gtin_ok(code: str) -> bool:
    """GS1 check digit for GTIN-8/12/13/14."""
    if not re.fullmatch(r"\d{8}|\d{12,14}", code or ""):
        return False
    digits = [int(c) for c in code]
    body, check = digits[:-1], digits[-1]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str = Field(pattern=SKU)
    name: str = Field(min_length=1, max_length=200)
    brand: Optional[str] = Field(None, max_length=80)
    category: Optional[str] = Field(None, max_length=120)
    gtin: Optional[str] = Field(None, max_length=14)
    cost: Optional[float] = Field(None, ge=0, description="Landed cost per unit")
    price: Optional[float] = Field(None, ge=0, description="List price per unit")
    currency: str = Field("EUR", min_length=3, max_length=3)
    supplier_id: Optional[str] = Field(None, max_length=32)
    supplier_sku: Optional[str] = Field(None, max_length=48)
    description: Optional[str] = Field(None, max_length=10_000)
    attributes: Dict[str, Any] = Field(default_factory=dict)
    images: List[str] = Field(default_factory=list, max_length=20)
    components: List[Dict[str, Any]] = Field(default_factory=list, max_length=30, description="Kit: [{sku, quantity}]")
    family: Optional[str] = Field(None, max_length=32, description="Catalogue family: which attributes the item needs")
    parent_sku: Optional[str] = Field(None, max_length=80, description="Variant of this parent product")

    @field_validator("gtin")
    @classmethod
    def _gtin(cls, v: Optional[str]) -> Optional[str]:
        if v and not gtin_ok(v):
            raise ValueError("GTIN check digit is wrong (8, 12, 13 or 14 digits)")
        return v or None


class Supplier(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Optional[str] = Field(None, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    email: Optional[str] = Field(None, max_length=200)
    edi_connection_id: Optional[str] = Field(None, max_length=32)
    lead_time_days: int = Field(14, ge=0, le=365)
    currency: str = Field("EUR", min_length=3, max_length=3)
    min_order_value: float = Field(0, ge=0)


class PoLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sku: str = Field(pattern=SKU)
    quantity: float = Field(gt=0, le=10_000_000)
    unit_price: Optional[float] = Field(None, ge=0)


class Erp:
    def __init__(self, store: CommerceStore, hub: Any = None) -> None:
        self.store, self.hub = store, hub
        self.inventory: Any = None  # set by Commerce: receipts book stock movements

    # ------------------------------------------------------------------ items
    def upsert_item(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        item = Item.model_validate(data)
        if item.supplier_id and not self.store.find(tenant, "supplier", item.supplier_id):
            raise ValueError(f"supplier {item.supplier_id} not found")
        if item.family and not self.store.find(tenant, "family", item.family):
            raise ValueError(f"family {item.family} not found")
        if item.parent_sku:
            parent = self.store.find(tenant, "item", item.parent_sku)
            if item.parent_sku == item.sku or parent is None:
                raise ValueError(f"parent {item.parent_sku} must be another existing item")
            if parent.get("parent_sku"):
                raise ValueError("a variant's parent cannot itself be a variant")
        clean = []
        for comp in item.components:
            sku, qty = str(comp.get("sku") or ""), float(comp.get("quantity") or 0)
            part = self.store.find(tenant, "item", sku)
            if sku == item.sku or part is None:
                raise ValueError(f"kit component {sku or '?'} must be another existing item")
            if part.get("components"):
                raise ValueError("a kit cannot contain another kit")
            if qty <= 0:
                raise ValueError("kit component quantities must be positive")
            clean.append({"sku": sku, "quantity": qty})
        item.components = clean
        return self.store.put(tenant, "item", item.sku, item.model_dump())

    def merge_item(self, tenant: str, sku: str, changes: Dict[str, Any]) -> Dict[str, Any]:
        """Update some fields of an existing item (attributes are merged, not replaced)."""
        current = self.store.get(tenant, "item", sku)
        data = {k: current.get(k) for k in Item.model_fields if k in current}
        for k, v in changes.items():
            if k == "attributes":
                data["attributes"] = {**(data.get("attributes") or {}), **{a: x for a, x in v.items() if x not in (None, "")}}
                for a, x in v.items():
                    if x in (None, ""):
                        data["attributes"].pop(a, None)
            else:
                data[k] = v
        return self.upsert_item(tenant, {k: v for k, v in data.items() if v is not None or k in ("brand", "category", "family")})

    def items(self, tenant: str, q: Optional[str] = None) -> List[Dict[str, Any]]:
        q = (q or "").lower()
        rows = self.store.list(tenant, "item", lambda d: not q or q in d["sku"].lower() or q in d["name"].lower())
        return sorted(rows, key=lambda d: d["sku"])

    def import_from_channels(self, tenant: str) -> int:
        """Create a minimal item for every SKU seen in channel stock or orders that the item master lacks."""
        if self.hub is None:
            return 0
        known = {d["sku"] for d in self.store.list(tenant, "item")}
        seen = {r["sku"] for r in self.hub.store.inventory(tenant)}
        for order in self.hub.store.orders(tenant, limit=10_000):
            seen |= {line["sku"] for line in order["lines"] if line.get("sku")}
        created = 0
        for sku in sorted(seen - known):
            if re.fullmatch(SKU, sku):
                self.store.put(tenant, "item", sku, Item(sku=sku, name=sku).model_dump())
                created += 1
        return created

    # ------------------------------------------------------------------ suppliers
    def upsert_supplier(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        supplier = Supplier.model_validate(data)
        if supplier.edi_connection_id and self.hub is not None:
            conn = self.hub.store.get_connection(tenant, supplier.edi_connection_id)  # KeyError -> 404
            if conn["type"] != "edi":
                raise ValueError("the supplier's connection must be an EDI partner connection")
        sid = supplier.id or new_id()
        return self.store.put(tenant, "supplier", sid, {**supplier.model_dump(), "id": sid})

    def suppliers(self, tenant: str) -> List[Dict[str, Any]]:
        return sorted(self.store.list(tenant, "supplier"), key=lambda d: d["name"].lower())

    # ------------------------------------------------------------------ purchase orders
    def create_po(self, tenant: str, supplier_id: str, lines: List[Dict[str, Any]], user: str,
                  source: str = "manual", note: Optional[str] = None) -> Dict[str, Any]:
        supplier = self.store.get(tenant, "supplier", supplier_id)
        clean = [PoLine.model_validate(line).model_dump() for line in lines]
        if not clean:
            raise ValueError("a purchase order needs at least one line")
        for line in clean:
            item = self.store.find(tenant, "item", line["sku"])
            if line["unit_price"] is None and item and item.get("cost") is not None:
                line["unit_price"] = item["cost"]
            line["supplier_sku"] = (item or {}).get("supplier_sku")
            line["received"] = 0.0
        pid = new_id()
        number = f"PO-{datetime.now(timezone.utc).strftime('%y%m%d')}-{pid[:5].upper()}"
        po = {"number": number, "supplier_id": supplier_id, "supplier_name": supplier["name"], "status": "draft",
              "currency": supplier.get("currency", "EUR"), "lines": clean, "source": source, "note": note,
              "created_by": user, "timeline": [{"at": now_iso(), "event": "created", "by": user, "detail": source}]}
        po["total"] = round(sum(line["quantity"] * (line["unit_price"] or 0) for line in clean), 2)
        return self.store.put(tenant, "purchase_order", pid, po)

    def purchase_orders(self, tenant: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.store.list(tenant, "purchase_order", lambda d: status is None or d["status"] == status)

    def _event(self, po: Dict[str, Any], event: str, by: str, detail: Any = None) -> None:
        po["timeline"].append({"at": now_iso(), "event": event, "by": by, "detail": detail})

    def send_po(self, tenant: str, po_id: str, user: str) -> Dict[str, Any]:
        with self.store.lock:
            po = self.store.get(tenant, "purchase_order", po_id)
            if po["status"] != "draft":
                raise ValueError(f"only draft purchase orders can be sent (this one is {po['status']})")
            supplier = self.store.get(tenant, "supplier", po["supplier_id"])
            if supplier.get("edi_connection_id") and self.hub is not None:
                result = self.hub.send_purchase_order(tenant, supplier["edi_connection_id"], {
                    "po_number": po["number"], "currency": po["currency"],
                    "lines": [{k: v for k, v in line.items() if k in ("sku", "quantity", "unit_price", "supplier_sku") and v is not None}
                              for line in po["lines"]]})
                po["sent_via"], po["edi"] = "edi", {"file": result.get("file"), "control_number": result.get("control_number")}
            else:
                po["sent_via"] = "manual"  # e-mail or portal outside the hub
            po["status"], po["sent_at"] = "sent", now_iso()
            self._event(po, "sent", user, po["sent_via"])
            return self.store.put(tenant, "purchase_order", po_id, po)

    def cancel_po(self, tenant: str, po_id: str, user: str) -> Dict[str, Any]:
        with self.store.lock:
            po = self.store.get(tenant, "purchase_order", po_id)
            if po["status"] not in ("draft", "sent", "acknowledged"):
                raise ValueError(f"a {po['status']} purchase order cannot be cancelled")
            po["status"] = "cancelled"
            self._event(po, "cancelled", user)
            return self.store.put(tenant, "purchase_order", po_id, po)

    def receive(self, tenant: str, po_id: str, lines: List[Dict[str, Any]], user: str,
                add_to_connection: Optional[str] = None, warehouse_id: Optional[str] = None) -> Dict[str, Any]:
        with self.store.lock:
            po = self.store.get(tenant, "purchase_order", po_id)
            if po["status"] in ("draft", "cancelled", "rejected", "received"):
                raise ValueError(f"cannot receive against a {po['status']} purchase order")
            by_sku = {line["sku"]: line for line in po["lines"]}
            stock_updates = []
            for raw in lines:
                got = PoLine.model_validate({"sku": raw["sku"], "quantity": raw["quantity"]})
                line = by_sku.get(got.sku)
                if line is None:
                    raise ValueError(f"{got.sku} is not on purchase order {po['number']}")
                line["received"] = round(line["received"] + got.quantity, 4)
                self.store.put(tenant, "receipt", new_id(), {"po_id": po_id, "po_number": po["number"], "sku": got.sku,
                                                              "quantity": got.quantity, "by": user, "source": "manual"})
                stock_updates.append((got.sku, got.quantity))
            complete = all(line["received"] >= line["quantity"] for line in po["lines"])
            po["status"] = "received" if complete else "partially_received"
            if complete:
                po["received_at"] = now_iso()
            self._event(po, "received", user, [{"sku": s, "quantity": q} for s, q in stock_updates])
            po = self.store.put(tenant, "purchase_order", po_id, po)
            if self.inventory is not None:
                self.inventory.on_received(tenant, po, stock_updates, warehouse_id, user)
        if add_to_connection and self.hub is not None:
            for sku, qty in stock_updates:  # add the units to that channel's available stock
                current = sum(r["quantity"] for r in self.hub.store.inventory(tenant, add_to_connection, sku))
                self.hub.set_inventory(tenant, add_to_connection, sku, int(current + qty))
        return po

    def receipts(self, tenant: str, po_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.store.list(tenant, "receipt", lambda d: po_id is None or d["po_id"] == po_id)

    # ------------------------------------------------------------------ EDI feedback
    def on_channel_event(self, tenant: str, cid: str, type_: str, payload: Dict[str, Any]) -> None:
        doc = payload.get("document") or {}
        number = doc.get("po_number")
        if not number or type_ not in ("edi_po_ack", "edi_ship_notice", "edi_invoice"):
            return
        with self.store.lock:
            match = self.store.list(tenant, "purchase_order", lambda d: d["number"] == number)
            if not match:
                return
            po = match[0]
            if type_ == "edi_po_ack":
                po["ack"] = {"status": doc.get("status"), "lines": doc.get("lines")}
                if po["status"] == "sent":
                    po["status"] = "rejected" if doc.get("status") == "rejected" else "acknowledged"
            elif type_ == "edi_ship_notice":
                po["shipment"] = {k: doc.get(k) for k in ("shipment_id", "carrier", "tracking", "lines")}
                if po["status"] in ("sent", "acknowledged"):
                    po["status"] = "shipped"
            else:
                po["invoice"] = {k: doc.get(k) for k in ("invoice_number", "invoice_date", "total", "lines")}
            self._event(po, type_, f"edi:{cid}", {k: doc.get(k) for k in ("status", "shipment_id", "invoice_number", "total")
                                                  if doc.get(k) is not None})
            self.store.put(tenant, "purchase_order", po["id"], po)
