"""Catalogue (PIM-lite): listing completeness per item and channel, GTIN checks, description drafts.

Descriptions are drafted by the local LLM (Ollama) when one is configured; otherwise a template is
filled from the item's own fields. Drafts are returned for review and only saved on request.
Only product data goes to the model; no customer data.
"""
from __future__ import annotations

import csv
import io
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.channels.connectors.demo import effective_type
from app.commerce.erp import gtin_ok
from app.commerce.store import CommerceStore, new_id

log = logging.getLogger(__name__)

# What marketplaces commonly reject a listing for; shops are more lenient.
BASE_CHECKS = ("name", "description", "images", "price", "category")
CHANNEL_CHECKS = {"amazon": ("gtin", "brand"), "ebay": ("gtin", "brand"), "mirakl": ("gtin", "brand"), "shopify": (), "woocommerce": ()}
MIN_DESCRIPTION = 150
CSV_FIELDS = ("sku", "name", "brand", "category", "family", "parent_sku", "gtin", "cost", "price", "currency", "supplier_sku", "description")
CHANNEL_TYPES = ("all", "amazon", "ebay", "mirakl", "shopify", "woocommerce")


class FamilyAttribute(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    label: str = Field(min_length=1, max_length=60)
    type: str = Field("text", pattern="^(text|number|select|boolean)$")
    options: List[str] = Field(default_factory=list, max_length=100)
    required_for: List[str] = Field(default_factory=list, max_length=6, description="'all' or channel types")


class Family(BaseModel):
    """A product family (e.g. "Yoga mats"): which attributes its items carry and which channels require them."""
    model_config = ConfigDict(extra="forbid")
    id: Optional[str] = Field(None, max_length=32)
    name: str = Field(min_length=1, max_length=80)
    attributes: List[FamilyAttribute] = Field(default_factory=list, max_length=60)
    variant_axes: List[str] = Field(default_factory=list, max_length=3, description="attribute codes that differ between variants")


def _msg(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
    return str(exc.args[0]) if exc.args else str(exc)


def _cell(v: Any) -> str:
    return "" if v is None else str(v)
MIN_NAME = 10


def _missing(item: Dict[str, Any], check: str) -> Optional[str]:
    value = item.get(check)
    if check == "name":
        return None if value and len(value) >= MIN_NAME else f"name shorter than {MIN_NAME} characters"
    if check == "description":
        return None if value and len(value) >= MIN_DESCRIPTION else f"description shorter than {MIN_DESCRIPTION} characters"
    if check == "images":
        return None if value else "no image"
    if check == "gtin":
        if not value:
            return "no GTIN/EAN"
        return None if gtin_ok(value) else "GTIN check digit is wrong"
    return None if value not in (None, "", [], {}) else f"no {check}"


def template_description(item: Dict[str, Any]) -> str:
    attrs = item.get("attributes") or {}
    parts = [f"{item['name']}{' by ' + item['brand'] if item.get('brand') else ''}."]
    if item.get("category"):
        parts.append(f"Category: {item['category']}.")
    if attrs:
        parts.append("Details: " + "; ".join(f"{k}: {v}" for k, v in list(attrs.items())[:12]) + ".")
    if item.get("gtin"):
        parts.append(f"EAN/GTIN {item['gtin']}.")
    return " ".join(parts)


class Catalogue:
    def __init__(self, store: CommerceStore, hub: Any, llm_factory: Callable[[], Any] = lambda: None, erp: Any = None) -> None:
        self.store, self.hub, self.llm_factory, self.erp = store, hub, llm_factory, erp

    def _listings(self, tenant: str) -> Dict[str, List[Dict[str, str]]]:
        if self.hub is None:
            return {}
        conns = {c["id"]: c for c in self.hub.store.list_connections(tenant)}
        out: Dict[str, List[Dict[str, str]]] = {}
        for row in self.hub.store.inventory(tenant):
            c = conns.get(row["connection_id"])
            if c:
                out.setdefault(row["sku"], []).append({"id": c["id"], "name": c["name"], "type": effective_type(c)})
        return out

    # ------------------------------------------------------------------ families
    def families(self, tenant: str) -> List[Dict[str, Any]]:
        return sorted(self.store.list(tenant, "family"), key=lambda f: f["name"].lower())

    def save_family(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        fam = Family.model_validate(data)
        codes = [a.code for a in fam.attributes]
        if len(codes) != len(set(codes)):
            raise ValueError("attribute codes must be unique within a family")
        for axis in fam.variant_axes:
            if axis not in codes:
                raise ValueError(f"variant axis {axis} must be one of the family's attributes")
        fid = fam.id or new_id()
        return self.store.put(tenant, "family", fid, {**fam.model_dump(), "id": fid})

    def _sold(self, tenant: str, days: int = 30) -> Dict[str, float]:
        if self.hub is None:
            return {}
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        out: Dict[str, float] = {}
        for o in self.hub.store.orders_between(tenant, since=since):
            for ln in o["lines"]:
                if ln.get("sku"):
                    out[ln["sku"]] = out.get(ln["sku"], 0.0) + float(ln.get("quantity") or 0)
        return out

    def products(self, tenant: str, q: Optional[str] = None, family: Optional[str] = None,
                 only_open: bool = False) -> List[Dict[str, Any]]:
        """Completeness per item and channel: base checks, marketplace checks and the family's required attributes.
        Sorted for enrichment: listings that are not ready and sell the most come first."""
        listings = self._listings(tenant)
        families = {f["id"]: f for f in self.store.list(tenant, "family")}
        sold = self._sold(tenant)
        items = self.store.list(tenant, "item")
        variants: Dict[str, List[str]] = {}
        for i in items:
            if i.get("parent_sku"):
                variants.setdefault(i["parent_sku"], []).append(i["sku"])
        q = (q or "").lower()
        rows = []
        for item in items:
            if q and q not in item["sku"].lower() and q not in item["name"].lower():
                continue
            if family and item.get("family") != family:
                continue
            fam = families.get(item.get("family") or "")

            def fam_missing(channel_type: Optional[str]) -> List[str]:
                if not fam:
                    return []
                attrs = item.get("attributes") or {}
                out = []
                for a in fam["attributes"]:
                    needed = "all" in a["required_for"] or (channel_type and channel_type in a["required_for"])
                    if needed and attrs.get(a["code"]) in (None, "", []):
                        out.append(f"no {a['label']}")
                return out

            base = [m for m in (_missing(item, c) for c in BASE_CHECKS) if m] + fam_missing(None)
            channels = []
            for ch in listings.get(item["sku"], []):
                extra = [m for m in (_missing(item, c) for c in CHANNEL_CHECKS.get(ch["type"], ())) if m] + fam_missing(ch["type"])
                issues = sorted(set(base + extra))
                channels.append({**ch, "issues": issues, "ready": not issues})
            checks = list(BASE_CHECKS) + sorted({c for ch in listings.get(item["sku"], []) for c in CHANNEL_CHECKS.get(ch["type"], ())})
            failed = {m for m in (_missing(item, c) for c in checks) if m}
            fam_needed = [a for a in (fam or {}).get("attributes", [])
                          if "all" in a["required_for"] or any(ch["type"] in a["required_for"] for ch in listings.get(item["sku"], []))]
            failed |= {m for ch in channels for m in ch["issues"] if m.startswith("no ") and any(m == f"no {a['label']}" for a in fam_needed)}
            total = len(checks) + len(fam_needed)
            row = {"sku": item["sku"], "name": item["name"], "brand": item.get("brand"), "gtin": item.get("gtin"),
                   "category": item.get("category"), "family": item.get("family"), "family_name": (fam or {}).get("name"),
                   "parent_sku": item.get("parent_sku"), "variants": sorted(variants.get(item["sku"], [])),
                   "attributes": item.get("attributes") or {}, "price": item.get("price"),
                   "images": len(item.get("images") or []), "description_length": len(item.get("description") or ""),
                   "completeness": round(1 - len(failed) / total, 3) if total else 1.0, "issues": sorted(failed),
                   "channels": channels, "sold_30d": sold.get(item["sku"], 0.0),
                   "not_ready": sum(1 for ch in channels if not ch["ready"])}
            if only_open and not row["issues"] and not row["not_ready"]:
                continue
            rows.append(row)
        rows.sort(key=lambda r: (-(r["not_ready"] > 0), -r["sold_30d"] if r["not_ready"] else 0, r["sku"]))
        return rows

    # ------------------------------------------------------------------ bulk edit and CSV
    BULK_FIELDS = ("brand", "category", "family", "price", "cost", "supplier_id", "parent_sku", "currency")

    def bulk_update(self, tenant: str, skus: List[str], fields: Dict[str, Any], attributes: Dict[str, Any]) -> Dict[str, Any]:
        bad = sorted(set(fields) - set(self.BULK_FIELDS))
        if bad:
            raise ValueError(f"cannot bulk-edit {bad}; allowed: {list(self.BULK_FIELDS)}")
        if not fields and not attributes:
            raise ValueError("nothing to change")
        changed, errors = [], []
        for sku in skus[:2000]:
            try:
                self.erp.merge_item(tenant, sku, {**fields, **({"attributes": attributes} if attributes else {})})
                changed.append(sku)
            except (KeyError, ValueError) as exc:
                errors.append({"sku": sku, "error": _msg(exc)})
        return {"changed": changed, "errors": errors}

    def export_csv(self, tenant: str) -> str:
        items = sorted(self.store.list(tenant, "item"), key=lambda i: i["sku"])
        attrs = sorted({a for i in items for a in (i.get("attributes") or {})})
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(list(CSV_FIELDS) + [f"attr:{a}" for a in attrs])
        for i in items:
            w.writerow([_cell(i.get(f)) for f in CSV_FIELDS] + [_cell((i.get("attributes") or {}).get(a)) for a in attrs])
        return buf.getvalue()

    def import_csv(self, tenant: str, text: str) -> Dict[str, Any]:
        """Create or update items from CSV (same columns as the export; attr:<code> columns for attributes).
        Empty cells leave a field unchanged. Each row is checked like a manual edit."""
        reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
        if not reader.fieldnames or "sku" not in reader.fieldnames:
            raise ValueError("the first row must hold column names, including sku")
        unknown = [c for c in reader.fieldnames if c not in CSV_FIELDS and not c.startswith("attr:")]
        if unknown:
            raise ValueError(f"unknown columns {unknown}")
        created, updated, errors = 0, 0, []
        rows = list(reader)
        if len(rows) > 20_000:
            raise ValueError("at most 20,000 rows per import")
        # parents first, so variants can point at them in the same file
        rows.sort(key=lambda r: bool((r.get("parent_sku") or "").strip()))
        for n, row in enumerate(rows, start=2):
            sku = (row.get("sku") or "").strip()
            fields: Dict[str, Any] = {}
            for f in CSV_FIELDS:
                v = (row.get(f) or "").strip()
                if f == "sku" or v == "":
                    continue
                fields[f] = float(v.replace(",", ".")) if f in ("cost", "price") else v
            attributes = {c[5:]: (row.get(c) or "").strip() for c in row if c and c.startswith("attr:") and (row.get(c) or "").strip()}
            try:
                if self.store.find(tenant, "item", sku):
                    self.erp.merge_item(tenant, sku, {**fields, **({"attributes": attributes} if attributes else {})})
                    updated += 1
                else:
                    if "name" not in fields:
                        raise ValueError("new items need a name")
                    self.erp.upsert_item(tenant, {"sku": sku, **fields, "attributes": attributes})
                    created += 1
            except (KeyError, ValueError) as exc:
                errors.append({"row": n, "sku": sku, "error": _msg(exc)})
        return {"created": created, "updated": updated, "errors": errors[:200], "error_count": len(errors)}

    def draft_description(self, tenant: str, sku: str, language: str = "en") -> Dict[str, Any]:
        item = self.store.get(tenant, "item", sku)
        llm = self.llm_factory()
        if llm is not None:
            facts = {k: item.get(k) for k in ("name", "brand", "category", "attributes") if item.get(k)}
            try:
                text = llm.generate(
                    "You write marketplace product descriptions. Use only the facts given; never invent specifications, "
                    "certifications or claims. 80-150 words, plain text, no headings, no prices.",
                    f"Language: {language}\nProduct facts: {facts}").strip()
                if text:
                    return {"sku": sku, "text": text, "source": "local_ai"}
            except Exception as exc:  # model down: fall back to the template
                log.warning("description draft failed: %s", exc)
        return {"sku": sku, "text": template_description(item), "source": "template"}

    def save_description(self, tenant: str, sku: str, text: str) -> Dict[str, Any]:
        with self.store.lock:
            item = self.store.get(tenant, "item", sku)
            item["description"] = text.strip()[:10_000]
            return self.store.put(tenant, "item", sku, item)
