"""Catalogue (PIM-lite): listing completeness per item and channel, GTIN checks, description drafts.

Descriptions are drafted by the local LLM (Ollama) when one is configured; otherwise a template is
filled from the item's own fields. Drafts are returned for review and only saved on request.
Only product data goes to the model; no customer data.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from app.channels.connectors.demo import effective_type
from app.commerce.erp import gtin_ok
from app.commerce.store import CommerceStore

log = logging.getLogger(__name__)

# What marketplaces commonly reject a listing for; shops are more lenient.
BASE_CHECKS = ("name", "description", "images", "price", "category")
CHANNEL_CHECKS = {"amazon": ("gtin", "brand"), "ebay": ("gtin", "brand"), "mirakl": ("gtin", "brand"), "shopify": (), "woocommerce": ()}
MIN_DESCRIPTION = 150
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
    def __init__(self, store: CommerceStore, hub: Any, llm_factory: Callable[[], Any] = lambda: None) -> None:
        self.store, self.hub, self.llm_factory = store, hub, llm_factory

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

    def products(self, tenant: str, q: Optional[str] = None) -> List[Dict[str, Any]]:
        listings = self._listings(tenant)
        q = (q or "").lower()
        rows = []
        for item in sorted(self.store.list(tenant, "item"), key=lambda d: d["sku"]):
            if q and q not in item["sku"].lower() and q not in item["name"].lower():
                continue
            base = [m for m in (_missing(item, c) for c in BASE_CHECKS) if m]
            channels = []
            for ch in listings.get(item["sku"], []):
                extra = [m for m in (_missing(item, c) for c in CHANNEL_CHECKS.get(ch["type"], ())) if m]
                channels.append({**ch, "issues": base + extra, "ready": not (base + extra)})
            checks = list(BASE_CHECKS) + sorted({c for ch in listings.get(item["sku"], []) for c in CHANNEL_CHECKS.get(ch["type"], ())})
            failed = {m for m in (_missing(item, c) for c in checks) if m}
            rows.append({"sku": item["sku"], "name": item["name"], "brand": item.get("brand"), "gtin": item.get("gtin"),
                         "images": len(item.get("images") or []), "description_length": len(item.get("description") or ""),
                         "completeness": round(1 - len(failed) / len(checks), 3), "issues": sorted(failed), "channels": channels})
        return rows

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
