"""Service inbox: customer cases with order context and drafted replies.

Replies are drafted by the local LLM (Ollama) when configured, else from templates, using the order's
status and tracking. Nothing is sent automatically: a reply is recorded on the case when the user
approves it; delivery goes through the channel's own messaging or e-mail (an optional webhook, e.g.
an n8n flow, receives approved replies).
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.commerce.store import CommerceStore, new_id, now_iso

log = logging.getLogger(__name__)
TOPICS = ("where_is_my_order", "return", "damaged", "invoice", "cancel", "product_question", "other")
KEYWORDS = {
    "where_is_my_order": ("where is", "tracking", "not arrived", "not received", "delivery", "wo ist", "sendung"),
    "return": ("return", "refund", "send back", "rücksend", "erstattung"),
    "damaged": ("damaged", "broken", "defect", "kaputt", "beschädigt"),
    "invoice": ("invoice", "receipt", "rechnung", "vat"),
    "cancel": ("cancel", "storn"),
}


def classify(text: str) -> str:
    low = (text or "").lower()
    for topic, words in KEYWORDS.items():
        if any(w in low for w in words):
            return topic
    return "other"


class CaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=10_000)
    customer_name: Optional[str] = Field(None, max_length=200)
    customer_email: Optional[str] = Field(None, max_length=200)
    customer_key: Optional[str] = Field(None, max_length=200)
    order_key: Optional[str] = Field(None, max_length=120)
    channel: Optional[str] = Field(None, max_length=60)


PLACEHOLDERS = ("customer_first_name", "customer_name", "order_number", "order_status", "carrier", "tracking", "shop_name")
TOPIC_RETURN_REASON = {"damaged": "damaged", "return": "changed_mind", "where_is_my_order": "late", "product_question": "not_as_described"}


class Macro(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Optional[str] = Field(None, max_length=32)
    name: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=5000)
    topic: Optional[str] = Field(None, pattern="^(" + "|".join(TOPICS) + ")$")
    close_after: bool = False


class ServiceRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(pattern="^(" + "|".join(TOPICS) + ")$")
    priority: str = Field("normal", pattern="^(high|normal|low)$")
    tags: List[str] = Field(default_factory=list, max_length=10)
    macro_id: Optional[str] = Field(None, max_length=32)


def _dt(v: str) -> datetime:
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


class Support:
    def __init__(self, store: CommerceStore, orders: Any, returns: Any,
                 llm_factory: Callable[[], Any] = lambda: None, deliver: Optional[Callable[..., Any]] = None) -> None:
        self.store, self.orders, self.returns, self.llm_factory = store, orders, returns, llm_factory
        self.deliver = deliver

    def open(self, tenant: str, data: Dict[str, Any], user: str) -> Dict[str, Any]:
        c = CaseIn.model_validate(data).model_dump()
        if not c["customer_key"] and c["customer_email"]:
            c["customer_key"] = c["customer_email"].strip().lower()
        cid = new_id()
        message = c.pop("message")
        topic = classify(f"{c['subject']} {message}")
        rule = next((r for r in self.settings(tenant)["rules"] if r["topic"] == topic), None)
        c.update(id=cid, status="open", topic=topic, opened_by=user, priority=(rule or {}).get("priority", "normal"),
                 tags=(rule or {}).get("tags", []), suggested_macro=(rule or {}).get("macro_id"),
                 messages=[{"at": now_iso(), "direction": "in", "text": message}])
        return self.store.put(tenant, "case", cid, c)

    def _sla(self, c: Dict[str, Any], cfg: Dict[str, Any], now: datetime) -> Dict[str, Any]:
        opened = _dt(c.get("created_at") or now.isoformat())
        first_out = next((m["at"] for m in c.get("messages", []) if m["direction"] == "out"), None)
        due = opened + timedelta(hours=cfg["first_response_hours"])
        res_due = opened + timedelta(hours=cfg["resolution_hours"])
        done_at = _dt(c["closed_at"]) if c.get("closed_at") else None
        return {"first_response_due": due.isoformat(), "responded_at": first_out,
                "first_response_breached": (_dt(first_out) if first_out else now) > due,
                "resolution_due": res_due.isoformat(), "resolution_breached": (done_at or now) > res_due and c["status"] != "waiting"}

    def cases(self, tenant: str, status: Optional[str] = None) -> List[Dict[str, Any]]:
        cfg, now = self.settings(tenant), datetime.now(timezone.utc)
        rows = self.store.list(tenant, "case", (lambda d: d["status"] == status) if status else None)
        rank = {"high": 0, "normal": 1, "low": 2}
        for c in rows:
            c["sla"] = self._sla(c, cfg, now)
            c.setdefault("priority", "normal")
            c.setdefault("tags", [])
        rows.sort(key=lambda c: (c["status"] == "closed", rank.get(c["priority"], 1),
                                 c["sla"]["first_response_due"] if not c["sla"]["responded_at"] else "9999", c.get("updated_at", "")))
        return rows

    # ------------------------------------------------------------------ macros (saved replies)
    def macros(self, tenant: str) -> List[Dict[str, Any]]:
        return sorted(self.store.list(tenant, "macro"), key=lambda m: m["name"].lower())

    def save_macro(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        m = Macro.model_validate(data)
        unknown = sorted(set(re.findall(r"{{\s*(\w+)\s*}}", m.text)) - set(PLACEHOLDERS))
        if unknown:
            raise ValueError(f"unknown placeholders {unknown}; use {list(PLACEHOLDERS)}")
        mid = m.id or new_id()
        return self.store.put(tenant, "macro", mid, {**m.model_dump(), "id": mid})

    def render_macro(self, tenant: str, cid: str, mid: str) -> Dict[str, Any]:
        c = self.store.get(tenant, "case", cid)
        m = self.store.get(tenant, "macro", mid)
        order = self._context(tenant, c).get("order") or {}
        values = {"customer_first_name": (c.get("customer_name") or "").split(" ")[0] or "there",
                  "customer_name": c.get("customer_name") or "", "order_number": order.get("external_id") or "",
                  "order_status": order.get("status") or "", "carrier": order.get("carrier") or "the carrier",
                  "tracking": order.get("tracking") or "", "shop_name": self.settings(tenant)["shop_name"] or "our shop"}
        text = re.sub(r"{{\s*(\w+)\s*}}", lambda mt: str(values.get(mt.group(1), mt.group(0))), m["text"])
        return {"case_id": cid, "macro_id": mid, "text": text, "close_after": m["close_after"], "source": "macro"}

    # ------------------------------------------------------------------ order actions from a case
    def action(self, tenant: str, cid: str, action: str, user: str, sku: Optional[str] = None) -> Dict[str, Any]:
        c = self.store.get(tenant, "case", cid)
        if not c.get("order_key"):
            raise ValueError("this case is not linked to an order")
        if action == "cancel_order":
            self.orders.cancel(tenant, c["order_key"], user)
            note = "Order cancelled from the case."
        elif action == "start_return":
            order = self.orders._order(tenant, c["order_key"])
            line = next((ln for ln in order["lines"] if ln.get("sku") and (not sku or ln["sku"] == sku)), None)
            if line is None:
                raise ValueError(f"{sku or 'no item'} is not on this order")
            r = self.returns.register(tenant, {"sku": line["sku"], "quantity": int(line.get("quantity") or 1),
                                               "reason": TOPIC_RETURN_REASON.get(c["topic"], "other"), "order_key": c["order_key"],
                                               "customer_key": c.get("customer_key"), "refund_amount": line.get("price"),
                                               "note": f"from case {cid}"}, user)
            note = f"Return started for {line['sku']} (return {r['id']})."
        else:
            raise ValueError("action must be cancel_order or start_return")
        with self.store.lock:
            c = self.store.get(tenant, "case", cid)
            c["messages"].append({"at": now_iso(), "direction": "note", "text": note, "by": user})
            return self.store.put(tenant, "case", cid, c)

    def add_message(self, tenant: str, cid: str, text: str) -> Dict[str, Any]:
        with self.store.lock:
            c = self.store.get(tenant, "case", cid)
            c["messages"].append({"at": now_iso(), "direction": "in", "text": text[:10_000]})
            c["status"] = "open"
            return self.store.put(tenant, "case", cid, c)

    def _context(self, tenant: str, c: Dict[str, Any]) -> Dict[str, Any]:
        ctx: Dict[str, Any] = {}
        if c.get("order_key"):
            order = next((o for o in self.orders.inbox(tenant, days=730) if o["key"] == c["order_key"]), None)
            if order:
                ctx["order"] = {k: order.get(k) for k in ("external_id", "status", "carrier", "tracking", "created_at")}
            rets = [r for r in self.returns.list(tenant) if r.get("order_key") == c["order_key"]]
            if rets:
                ctx["returns"] = [{k: r.get(k) for k in ("sku", "status", "disposition", "refund_amount")} for r in rets]
        return ctx

    def _template(self, c: Dict[str, Any], ctx: Dict[str, Any]) -> str:
        name = (c.get("customer_name") or "").split(" ")[0] or "there"
        order = ctx.get("order")
        ref = f" for order {order['external_id']}" if order else ""
        body = {
            "where_is_my_order": (f"your order{ref} has shipped with {order.get('carrier') or 'the carrier'}"
                                  + (f", tracking number {order['tracking']}" if order.get("tracking") else "") + "."
                                  if order and order["status"] == "shipped" else
                                  f"your order{ref} is being prepared; we will send tracking details as soon as it ships."),
            "return": (f"we have received your return{ref} and it is being processed." if ctx.get("returns")
                       else f"you can return the item{ref}; we will confirm the steps and refund once it arrives."),
            "damaged": f"we are sorry the item{ref} arrived damaged. Could you send a photo? We will arrange a replacement or refund.",
            "invoice": f"we will send the invoice{ref} to you shortly.",
            "cancel": (f"your order{ref} has already shipped, so it cannot be cancelled; you can return it instead."
                       if order and order["status"] == "shipped" else f"we are checking whether your order{ref} can still be cancelled."),
        }.get(c["topic"], "thank you for your message. We are looking into it and will get back to you shortly.")
        return f"Hello {name},\n\n{body[0].upper() + body[1:]}\n\nKind regards"

    def draft_reply(self, tenant: str, cid: str) -> Dict[str, Any]:
        c = self.store.get(tenant, "case", cid)
        ctx = self._context(tenant, c)
        llm = self.llm_factory()
        if llm is not None:
            thread = "\n".join(f"{'Customer' if m['direction'] == 'in' else 'Us'}: {m['text']}" for m in c["messages"][-6:])
            try:
                text = llm.generate(
                    "You draft polite, short customer-service replies for an online shop. Use only the facts in the "
                    "context; never promise refunds, dates or compensation that are not in it. Reply in the customer's language.",
                    f"Context: {ctx}\nTopic: {c['topic']}\nConversation:\n{thread}").strip()
                if text:
                    return {"case_id": cid, "text": text, "source": "local_ai", "context": ctx}
            except Exception as exc:
                log.warning("reply draft failed: %s", exc)
        return {"case_id": cid, "text": self._template(c, ctx), "source": "template", "context": ctx}

    def reply(self, tenant: str, cid: str, text: str, user: str) -> Dict[str, Any]:
        """Record an approved reply; hand it to the delivery webhook if one is set."""
        with self.store.lock:
            c = self.store.get(tenant, "case", cid)
            if c["status"] == "closed":
                raise ValueError("case is closed")
            msg = {"at": now_iso(), "direction": "out", "text": text.strip()[:10_000], "by": user, "delivered": False}
            settings = self.store.find(tenant, "setting", "support") or {}
            if settings.get("reply_webhook_url") and self.deliver is not None:
                try:
                    self.deliver(settings["reply_webhook_url"], {"case_id": cid, "order_key": c.get("order_key"),
                                                                 "channel": c.get("channel"), "to": c.get("customer_email"),
                                                                 "text": msg["text"]},
                                 idempotency_key=f"reply:{cid}:{len(c['messages'])}")
                    msg["delivered"] = True
                except Exception as exc:  # keep the approved reply; show why it did not go out
                    msg["delivery_error"] = str(exc)[:300]
            c["messages"].append(msg)
            c["status"] = "waiting"
            return self.store.put(tenant, "case", cid, c)

    def close(self, tenant: str, cid: str, user: str) -> Dict[str, Any]:
        with self.store.lock:
            c = self.store.get(tenant, "case", cid)
            c.update(status="closed", closed_by=user, closed_at=now_iso())
            return self.store.put(tenant, "case", cid, c)

    def settings(self, tenant: str) -> Dict[str, Any]:
        doc = self.store.find(tenant, "setting", "support") or {}
        return {"reply_webhook_url": doc.get("reply_webhook_url"), "first_response_hours": int(doc.get("first_response_hours", 24)),
                "resolution_hours": int(doc.get("resolution_hours", 72)), "rules": doc.get("rules", []), "shop_name": doc.get("shop_name")}

    def save_settings(self, tenant: str, data: Dict[str, Any]) -> Dict[str, Any]:
        merged = {**self.settings(tenant), **data}
        url = (merged.get("reply_webhook_url") or "").strip() or None
        if url and not url.startswith(("https://", "http://")):
            raise ValueError("reply_webhook_url must be an http(s) URL")
        first, resolution = int(merged["first_response_hours"]), int(merged["resolution_hours"])
        if not 1 <= first <= 720 or not first <= resolution <= 2160:
            raise ValueError("targets: first response 1-720 hours, resolution at least the first response and at most 2160 hours")
        rules = [ServiceRule.model_validate(r).model_dump() for r in merged.get("rules") or []]
        for r in rules:
            if r["macro_id"] and not self.store.find(tenant, "macro", r["macro_id"]):
                raise ValueError(f"macro {r['macro_id']} not found")
        self.store.put(tenant, "setting", "support", {"reply_webhook_url": url, "first_response_hours": first, "resolution_hours": resolution,
                                                      "rules": rules, "shop_name": (merged.get("shop_name") or "").strip()[:80] or None})
        return self.settings(tenant)
