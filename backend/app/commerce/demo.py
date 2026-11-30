"""Demo workspace: a realistic sample company so every Trading Hub product has data to show.

Loads ~30 SKUs in 5 categories, 5 suppliers, 3 simulated channels (Amazon-, eBay- and Shopify-like) with six
months of seasonal sales, warehouses and routing, fulfilments, purchase orders, price rules, returns and
service cases. Everything it creates is recorded, so "remove" deletes exactly the demo data. Customers use
reserved example.com addresses; nothing leaves this computer.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.channels.connectors.demo import DemoConnector
from app.commerce.store import new_id

DAYS = 180
# (sku, name, category, cost, price, units per day across channels, peak month or None, gtin?, image?, description?)
CATALOGUE: List[Tuple[str, str, str, float, float, float, Optional[int], bool, bool, bool]] = [
    ("YM-4", "Yoga mat 4 mm, natural rubber", "Yoga & fitness", 9.5, 29.99, 3.2, 1, True, True, True),
    ("YM-6", "Yoga mat 6 mm, natural rubber", "Yoga & fitness", 11.0, 34.99, 4.5, 1, True, True, True),
    ("YM-8", "Yoga mat 8 mm, extra cushioning", "Yoga & fitness", 13.0, 39.99, 1.8, 1, True, True, False),
    ("YB-CORK", "Cork yoga block", "Yoga & fitness", 3.2, 12.99, 2.6, 1, True, True, True),
    ("YS-STRAP", "Cotton yoga strap 2.5 m", "Yoga & fitness", 1.4, 7.99, 1.5, 1, False, True, False),
    ("FR-45", "Foam roller 45 cm", "Yoga & fitness", 5.8, 21.99, 1.9, 1, True, False, True),
    ("KB-08", "Cast iron kettlebell 8 kg", "Yoga & fitness", 12.5, 32.99, 1.1, 1, True, True, True),
    ("KB-12", "Cast iron kettlebell 12 kg", "Yoga & fitness", 16.0, 42.99, 0.7, 1, True, True, False),
    ("KN-CHEF20", "Chef's knife 20 cm, forged steel", "Kitchen", 14.0, 49.99, 2.2, 11, True, True, True),
    ("CB-OAK", "Oak cutting board 40 x 25 cm", "Kitchen", 8.0, 27.99, 2.4, 11, True, True, True),
    ("PAN-CI24", "Cast iron pan 24 cm", "Kitchen", 11.5, 36.99, 1.6, 11, True, True, False),
    ("PAN-CI28", "Cast iron pan 28 cm", "Kitchen", 14.5, 44.99, 1.3, 11, True, False, False),
    ("MUG-ENM", "Enamel mug 350 ml", "Kitchen", 2.1, 9.99, 3.8, 11, True, True, True),
    ("SPICE-12", "Spice jar set, 12 pieces", "Kitchen", 6.5, 24.99, 1.4, 11, False, True, True),
    ("WC-10L", "Metal watering can 10 l", "Garden", 7.8, 26.99, 1.5, 5, True, True, True),
    ("HOSE-25", "Garden hose 25 m with fittings", "Garden", 12.0, 39.99, 1.7, 6, True, True, False),
    ("SHEAR-PRO", "Bypass pruning shears", "Garden", 6.2, 22.99, 1.2, 4, True, True, True),
    ("BED-RAISED", "Raised garden bed 120 x 60 cm", "Garden", 24.0, 79.99, 0.6, 4, True, False, False),
    ("SOLAR-6", "Solar garden lights, 6 pack", "Garden", 7.5, 24.99, 2.0, 6, False, True, False),
    ("DUV-135", "Linen duvet cover 135 x 200 cm", "Home textiles", 21.0, 69.99, 1.4, 10, True, True, True),
    ("DUV-155", "Linen duvet cover 155 x 220 cm", "Home textiles", 25.0, 79.99, 1.1, 10, True, True, True),
    ("THROW-WOOL", "Wool throw 130 x 170 cm", "Home textiles", 18.0, 59.99, 1.6, 11, True, True, False),
    ("CUSH-GRY", "Cushion cover 50 x 50 cm, grey", "Home textiles", 3.0, 14.99, 2.1, 10, True, True, True),
    ("CUSH-SAGE", "Cushion cover 50 x 50 cm, sage", "Home textiles", 3.0, 14.99, 1.7, 10, True, False, True),
    ("CURT-BLK", "Blackout curtain 140 x 245 cm", "Home textiles", 11.0, 34.99, 1.3, None, True, True, False),
    ("DOGBED-M", "Orthopaedic dog bed M", "Pet", 15.0, 49.99, 1.5, None, True, True, True),
    ("DOGBED-L", "Orthopaedic dog bed L", "Pet", 19.0, 64.99, 1.0, None, True, True, True),
    ("CAT-TREE", "Cat tree 120 cm", "Pet", 22.0, 69.99, 0.6, 12, True, False, False),
    ("LICK-MAT", "Silicone lick mat", "Pet", 1.6, 8.99, 2.8, None, False, True, True),
    ("BOWL-TRVL", "Collapsible travel bowl", "Pet", 1.2, 6.99, 1.9, 6, True, True, False),
]
BRANDS = {"Yoga & fitness": "Asana Gear", "Kitchen": "Kochwerk", "Garden": "Gartenfreund",
          "Home textiles": "Lumen Living", "Pet": "Pfotenglück"}
SUPPLIERS = {"Yoga & fitness": ("Shenzhen Active Co.", 35), "Kitchen": ("Solingen Metallwaren", 10),
             "Garden": ("GreenLeaf Imports", 28), "Home textiles": ("Baltic Linen", 18), "Pet": ("PetPal Europe", 12)}
CHANNELS = [  # name, imitated channel, share of demand, price factor, countries, order prefix
    ("Amazon DE (demo)", "amazon", 0.5, 1.0, ["DE", "DE", "DE", "AT"], "AMZ-"),
    ("eBay DE (demo)", "ebay", 0.2, 0.97, ["DE", "DE", "AT"], "EB-"),
    ("Own shop (demo)", "shopify", 0.3, 0.95, ["DE", "DE", "AT", "CH", "FR", "NL", "BE"], "WEB-"),
]
FIRST = ["Anna", "Lukas", "Mia", "Leon", "Emma", "Paul", "Sofia", "Jonas", "Lea", "Felix", "Marie", "Noah", "Clara",
         "Elias", "Lena", "Ben", "Hannah", "Finn", "Laura", "Tom", "Julia", "Max", "Sarah", "David", "Nina"]
LAST = ["Müller", "Schmidt", "Schneider", "Fischer", "Weber", "Meyer", "Wagner", "Becker", "Schulz", "Hoffmann",
        "Koch", "Richter", "Klein", "Wolf", "Neumann", "Schwarz", "Braun", "Zimmermann", "Krüger", "Hartmann"]
# Stock at the end of the history, in days of demand: some SKUs run short, some are overstocked.
COVER_DAYS = {"YM-6": 6, "KB-08": 9, "PAN-CI24": 4, "HOSE-25": 3, "DOGBED-M": 8, "SOLAR-6": 0, "CAT-TREE": 240, "BED-RAISED": 150}
CASES = [
    ("Where is my parcel?", "Hello, I ordered a week ago and the parcel has not arrived yet. Can you check?"),
    ("Item arrived damaged", "The pan arrived with a crack in the handle. What can I do?"),
    ("Invoice needed", "Could you send me an invoice with VAT for my company?"),
    ("Cancel my order please", "I ordered the wrong size, please cancel the order."),
    ("Question about the yoga mat", "Is the 6 mm mat suitable for hot yoga?"),
    ("Return request", "I would like to return the cushion cover, the colour does not match. How do I get a refund?"),
    ("Wo ist meine Sendung?", "Hallo, meine Bestellung ist noch nicht angekommen. Können Sie die Sendung prüfen?"),
    ("Wrong item received", "I received the 4 mm mat instead of the 8 mm one."),
]
RETURN_REASONS = ["changed_mind"] * 4 + ["too_small", "damaged", "defective", "not_as_described", "wrong_item", "late"]


def gtin13(rng: random.Random) -> str:
    body = "400" + "".join(str(rng.randint(0, 9)) for _ in range(9))
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(body))
    return body + str((10 - total % 10) % 10)


class DemoWorkspace:
    def __init__(self, commerce: Any, hub: Any) -> None:
        self.c, self.hub = commerce, hub

    def status(self, tenant: str) -> Dict[str, Any]:
        doc = self.c.store.find(tenant, "setting", "demo")
        if not doc:
            return {"loaded": False}
        return {"loaded": True, "loaded_at": doc.get("loaded_at"), "connections": len(doc.get("connections", [])),
                "documents": len(doc.get("docs", [])), "orders": doc.get("orders", 0)}

    def load(self, tenant: str, user: str, now: Optional[datetime] = None, days: int = DAYS) -> Dict[str, Any]:
        if self.c.store.find(tenant, "setting", "demo"):
            raise ValueError("the demo workspace is already loaded; remove it first")
        now = now or datetime.now(timezone.utc)
        rng = random.Random(f"{tenant}-demo")
        created: List[Tuple[str, str]] = []

        def keep(kind: str, doc: Dict[str, Any]) -> Dict[str, Any]:
            created.append((kind, doc["id"]))
            return doc

        # suppliers and items
        suppliers = {cat: keep("supplier", self.c.erp.upsert_supplier(tenant, {"name": name, "lead_time_days": lead,
                                                                                    "email": f"orders@{name.split()[0].lower()}.example.com"}))
                     for cat, (name, lead) in SUPPLIERS.items()}
        # catalogue families: which attributes each kind of product needs, and for which channels
        fam_yoga = keep("family", self.c.catalogue.save_family(tenant, {
            "name": "Yoga & fitness", "variant_axes": ["thickness_mm"], "attributes": [
                {"code": "material", "label": "Material", "type": "select", "options": ["rubber", "cork", "cotton", "steel"], "required_for": ["all"]},
                {"code": "thickness_mm", "label": "Thickness (mm)", "type": "number", "required_for": ["amazon"]},
                {"code": "weight_kg", "label": "Weight (kg)", "type": "number", "required_for": ["amazon", "ebay"]}]}))
        fam_home = keep("family", self.c.catalogue.save_family(tenant, {
            "name": "Home & kitchen", "attributes": [
                {"code": "material", "label": "Material", "type": "text", "required_for": ["all"]},
                {"code": "dishwasher_safe", "label": "Dishwasher safe", "type": "boolean", "required_for": ["amazon"]},
                {"code": "dimensions_cm", "label": "Dimensions (cm)", "type": "text", "required_for": ["amazon", "ebay"]}]}))
        families = {"Yoga & fitness": fam_yoga["id"], "Kitchen": fam_home["id"], "Home textiles": fam_home["id"]}
        if not self.c.store.find(tenant, "item", "YM"):
            keep("item", self.c.erp.upsert_item(tenant, {
                "sku": "YM", "name": "Yoga mat, natural rubber (all thicknesses)", "category": "Yoga & fitness", "brand": "Asana Gear",
                "family": fam_yoga["id"], "attributes": {"material": "rubber"}}))
        for sku, name, cat, cost, price, _, _, has_gtin, has_img, has_desc in CATALOGUE:
            if self.c.store.find(tenant, "item", sku):
                continue  # never overwrite the user's own items
            item = {"sku": sku, "name": name, "category": cat, "brand": BRANDS[cat] if rng.random() > 0.1 else None,
                    "cost": cost, "price": price, "supplier_id": suppliers[cat]["id"], "supplier_sku": f"S-{sku}",
                    "gtin": gtin13(rng) if has_gtin else None,
                    "images": [f"https://images.example.com/{sku.lower()}-1.jpg"] if has_img else [],
                    "description": (f"{name} from {BRANDS[cat]}. " + "Made for everyday use, tested for durability and easy to care for. " * 3)
                    if has_desc else None, "attributes": {"material": rng.choice(["rubber", "steel", "linen", "cotton", "oak", "silicone"]),
                                                        "bin": f"{'ABCDE'[list(BRANDS).index(cat)]}-{rng.randint(1, 12):02d}-{rng.randint(1, 5)}"}}
            if cat in families:
                item["family"] = families[cat]
                if rng.random() > 0.35:
                    item["attributes"]["weight_kg"] = round(rng.uniform(0.3, 12), 1)
                    item["attributes"]["dimensions_cm"] = f"{rng.randint(10, 180)} x {rng.randint(10, 80)} x {rng.randint(1, 30)}"
            if sku.startswith("YM-"):
                item.update(parent_sku="YM", attributes={**item["attributes"], "material": "rubber", "thickness_mm": int(sku.split("-")[1])})
            keep("item", self.c.erp.upsert_item(tenant, item))

        # customers (reserved example.com addresses), a few loyal ones buy often
        customers = []
        for i in range(2600):
            first, last = rng.choice(FIRST), rng.choice(LAST)
            customers.append({"id": f"cust-{i}", "email": f"{first.lower()}.{last.lower().replace('ü', 'ue').replace('ö', 'oe')}{i}@example.com",
                              "name": f"{first} {last}"})
        weights = [20 if i < 60 else (4 if i < 460 else 1) for i in range(len(customers))]  # a few loyal buyers, many one-off

        # channels with six months of sales
        connections, total_orders = [], 0
        for name, profile, share, factor, countries, prefix in CHANNELS:
            conn = self.hub.add(tenant, "demo", name, {"profile": profile, "prefix": prefix, "seed": f"{tenant}-{prefix}"}, sync_minutes=60)
            connections.append(conn["id"])
            connector = self.hub.connector(tenant, conn["id"])
            listings = {sku: {"rate": rate * share, "price": round(price * factor, 2), "base_price": round(price * factor, 2),
                              "peak_month": peak, "stock": 10 ** 6, "stock_limited": False}
                        for sku, _, _, _, price, rate, peak, *_ in CATALOGUE}
            state = {"listings": listings, "orders": [], "customers": customers, "customer_weights": weights,
                     "countries": countries, "generated_until": (now - timedelta(days=days)).isoformat(), "seq": 10_000}
            connector.simulate(state, now)
            for sku, listing in listings.items():
                rate = next(r for s, _, _, _, _, r, *_ in CATALOGUE if s == sku)
                listing["stock"] = int(round(rate * COVER_DAYS.get(sku, rng.randint(25, 70))))
                listing["stock_limited"] = True
            connector.save(state)
            total_orders += self.hub.store.bulk_orders(tenant, conn["id"], state["orders"])
            for sku, listing in listings.items():
                self.hub.store.set_inventory(tenant, conn["id"], sku, float(listing["stock"]))
            self.hub.store.update_connection(tenant, conn["id"], cursor={"synced": True, "orders_since": now.isoformat()},
                                             last_sync_at=now.isoformat())

        # warehouses, routing, fulfilments
        own = keep("warehouse", self.c.orders.save_warehouse(tenant, {"name": "Own DC Leipzig", "kind": "own", "country": "DE"}))
        tpl = keep("warehouse", self.c.orders.save_warehouse(tenant, {"name": "Benelux & FR 3PL", "kind": "3pl", "country": "NL"}))
        self.c.orders.save_routing(tenant, {"rules": [{"warehouse_id": tpl["id"], "countries": ["FR", "NL", "BE"]}],
                                            "default_warehouse_id": own["id"], "auto_route": False, "split_by_stock": True})
        keep("order_rule", self.c.orders.save_rule(tenant, {"name": "Large orders: check before shipping", "priority": 10,
                                                            "min_total": 150, "hold_reason": "order value over 150 EUR", "tags": ["review"]}))
        keep("order_rule", self.c.orders.save_rule(tenant, {"name": "Bulky goods", "priority": 20, "sku_prefix": "BED-", "tags": ["bulky"]}))
        # stock ledger: opening balances (80% own DC, 20% 3PL) at the end of the history, plus a kit
        opening = []
        for sku, *_ in CATALOGUE:
            total = sum(r["quantity"] for r in self.hub.store.inventory(tenant, connections[0], sku))
            near = int(total * 0.8)
            opening += [(sku, own["id"], near, "opening", "demo", "opening balance"),
                        (sku, tpl["id"], total - near, "opening", "demo", "opening balance")]
        self.c.inventory.moves_bulk(tenant, opening, user, at=(now - timedelta(days=1)).isoformat())
        if not self.c.store.find(tenant, "item", "YOGA-SET"):
            keep("item", self.c.erp.upsert_item(tenant, {
                "sku": "YOGA-SET", "name": "Yoga starter set: mat 6 mm, cork block and strap", "category": "Yoga & fitness",
                "brand": "Asana Gear", "price": 49.99, "cost": 15.6, "supplier_id": suppliers["Yoga & fitness"]["id"],
                "components": [{"sku": "YM-6", "quantity": 1}, {"sku": "YB-CORK", "quantity": 1}, {"sku": "YS-STRAP", "quantity": 1}]}))
        rows = []
        for cid in connections:
            for o in self.hub.store.orders(tenant, cid, limit=100_000):
                at = datetime.fromisoformat(o["created_at"])
                age = (now - at).total_seconds() / 86400
                if o["status"] == "Canceled" or age < 0.5:
                    continue
                wid = tpl["id"] if o["country"] in ("FR", "NL", "BE") else own["id"]
                routed = (at + timedelta(hours=2)).isoformat()
                f = {"status": "routed", "warehouse_id": wid, "routed_at": routed,
                     "events": [{"at": routed, "event": "routed", "by": "demo", "warehouse_id": wid}]}
                if age >= 2:
                    shipped = (at + timedelta(hours=26)).isoformat()
                    carrier = rng.choice(["DHL", "DHL", "DPD", "Hermes"])
                    f.update(status="shipped", carrier=carrier, tracking=f"{carrier[:2].upper()}{rng.randint(10**9, 10**10 - 1)}",
                             shipped_at=shipped)
                    f["events"].append({"at": shipped, "event": "shipped", "by": "demo", "carrier": carrier})
                rows.append((f"{cid}:{o['external_id']}", f, f["events"][-1]["at"]))
        self.c.store.put_bulk(tenant, "fulfilment", rows)

        # purchase orders: received history, open orders in flight, one draft from reorder suggestions
        for cat, sup in suppliers.items():
            skus = [s for s, _, c, *_ in CATALOGUE if c == cat]
            lead = sup["lead_time_days"]
            for k, (sent_days_ago, state_) in enumerate([(lead + 70, "received"), (lead + 30, "received"), (max(lead - 5, 3), "sent")]):
                lines = [{"sku": s, "quantity": rng.choice([50, 100, 150, 200])} for s in rng.sample(skus, min(3, len(skus)))]
                po = self.c.erp.create_po(tenant, sup["id"], lines, user, source="demo")
                sent = now - timedelta(days=sent_days_ago)
                po.update(status=state_, sent_via="manual", sent_at=sent.isoformat())
                po["timeline"].append({"at": sent.isoformat(), "event": "sent", "by": user, "detail": "manual"})
                if state_ == "received":
                    late = rng.choice([-2, -1, 0, 0, 2, 5]) if cat != "Garden" else rng.choice([4, 9])
                    received = sent + timedelta(days=lead + late)
                    short = rng.random() < 0.3
                    for line in po["lines"]:
                        line["received"] = line["quantity"] - (10 if short else 0)
                        rid = new_id()
                        self.c.store.put(tenant, "receipt", rid, {"po_id": po["id"], "po_number": po["number"], "sku": line["sku"],
                                                                  "quantity": line["received"], "by": user}, at=received.isoformat())
                        created.append(("receipt", rid))
                    po.update(received_at=received.isoformat())
                    po["timeline"].append({"at": received.isoformat(), "event": "received", "by": user, "detail": None})
                keep("purchase_order", self.c.store.put(tenant, "purchase_order", po["id"], po, at=sent.isoformat()))
        for po in self.c.purchasing.create_pos(tenant, user, skus=["SOLAR-6"]):
            created.append(("purchase_order", po["id"]))

        # demand planning: a new colour without history (forecast from its sibling) and a promotion ahead
        if not self.c.store.find(tenant, "item", "YM-6-PLUM"):
            keep("item", self.c.erp.upsert_item(tenant, {
                "sku": "YM-6-PLUM", "name": "Yoga mat 6 mm, natural rubber, plum", "category": "Yoga & fitness", "brand": "Asana Gear",
                "cost": 11.0, "price": 34.99, "supplier_id": suppliers["Yoga & fitness"]["id"], "family": fam_yoga["id"], "parent_sku": "YM",
                "attributes": {"like_sku": "YM-6", "like_factor": 0.4, "bin": "A-02-1", "material": "rubber", "thickness_mm": 6}}))
        start = (now + timedelta(days=14)).date()
        keep("promotion", self.c.demand.save_promotion(tenant, {
            "name": "Kitchen week -15%", "start": start.isoformat(), "end": (start + timedelta(days=6)).isoformat(),
            "uplift_pct": 0.6, "price_discount_pct": 0.15, "category": "Kitchen"}, user))

        # pricing
        keep("price_rule", self.c.pricing.save_rule(tenant, {"name": "Default: cost plus 150%", "priority": 100, "strategy": "cost_plus",
                                                             "markup_pct": 1.5, "min_margin_pct": 0.2, "rounding": "99"}))
        keep("price_rule", self.c.pricing.save_rule(tenant, {"name": "Pet: list price", "priority": 50, "category": "Pet",
                                                             "strategy": "list", "min_margin_pct": 0.25, "rounding": "99"}))
        keep("price_rule", self.c.pricing.save_rule(tenant, {
            "name": "Amazon: beat the Buy Box by 1%", "priority": 20, "connection_ids": [connections[0]], "strategy": "competitor",
            "undercut_pct": 0.01, "markup_pct": 1.5, "min_margin_pct": 0.2, "max_markup_pct": 5, "rounding": "99",
            "overstock_days": 120, "overstock_discount_pct": 0.1, "understock_days": 14, "understock_raise_pct": 0.05}))
        self.c.pricing.refresh_competitors(tenant)
        created.extend(("competitor_price", p["id"]) for p in self.c.pricing.competitor_prices(tenant))

        # profit: cost model and two months of ad spend (Amazon ads on bestsellers, shop ads on the own shop)
        self.c.profit.save_cost_model(tenant, {"shipping_per_order": 4.9, "shipping_by_country": {"AT": 6.9, "CH": 12.0, "FR": 7.5, "NL": 6.5, "BE": 6.5},
                                               "shipping_by_warehouse": {tpl["id"]: 5.8}, "packaging_per_order": 0.6,
                                               "payment_fee_pct": 0.015, "payment_fee_fixed": 0.25})
        ad_rows = []
        for d in range(60):
            day = (now - timedelta(days=d + 1)).date().isoformat()
            for sku in ("YM-6", "KN-CHEF20", "DOGBED-M"):
                ad_rows.append((new_id(), {"date": day, "amount": round(rng.uniform(20, 60), 2), "connection_id": connections[0], "sku": sku,
                                           "campaign": f"Sponsored Products {sku}"}, f"{day}T00:00:00+00:00"))
            ad_rows.append((new_id(), {"date": day, "amount": round(rng.uniform(40, 90), 2), "connection_id": connections[2], "sku": None,
                                       "campaign": "Shopping ads"}, f"{day}T00:00:00+00:00"))
        self.c.store.put_bulk(tenant, "ad_spend", ad_rows)
        created.extend(("ad_spend", r[0]) for r in ad_rows)

        # service: saved replies and topic rules (before the demo cases so the rules apply)
        wismo = keep("macro", self.c.support.save_macro(tenant, {
            "name": "Where is my order", "topic": "where_is_my_order",
            "text": "Hello {{customer_first_name}},\n\nyour order {{order_number}} is {{order_status}}. "
                    "It travels with {{carrier}}, tracking number {{tracking}}.\n\nKind regards\n{{shop_name}}"}))
        keep("macro", self.c.support.save_macro(tenant, {
            "name": "Damaged item: ask for a photo", "topic": "damaged", "text": "Hello {{customer_first_name}},\n\nwe are sorry "
            "about the damaged item from order {{order_number}}. Please reply with a photo and we will send a replacement right away."
            "\n\nKind regards\n{{shop_name}}"}))
        self.c.support.save_settings(tenant, {"shop_name": "Demo Living GmbH", "first_response_hours": 24, "resolution_hours": 72,
                                              "rules": [{"topic": "damaged", "priority": "high", "tags": ["quality"]},
                                                        {"topic": "where_is_my_order", "priority": "normal", "tags": ["wismo"],
                                                         "macro_id": wismo["id"]}]})
        # returns and service cases on real demo orders
        recent = [o for cid in connections for o in self.hub.store.orders(tenant, cid, limit=400)
                  if o["status"] != "Canceled" and o.get("customer")]
        rng.shuffle(recent)
        for i, o in enumerate(recent[:24]):
            line = o["lines"][0]
            r = self.c.returns.register(tenant, {"sku": line["sku"], "quantity": 1, "reason": rng.choice(RETURN_REASONS),
                                                 "order_key": f"{o['connection_id']}:{o['external_id']}",
                                                 "refund_amount": line["price"], "customer_key": o["customer"]["email"]}, "demo")
            if i % 3:
                r = self.c.returns.grade(tenant, r["id"], rng.choice("AABBCD"), "demo")
                if i % 3 == 2:
                    r = self.c.returns.close(tenant, r["id"], "demo")
            at = (datetime.fromisoformat(o["created_at"]) + timedelta(days=rng.randint(5, 12))).isoformat()
            keep("return", self.c.store.put(tenant, "return", r["id"], r, at=min(at, now.isoformat())))
        for i, (subject, text) in enumerate(CASES):
            o = recent[30 + i]
            case = self.c.support.open(tenant, {"subject": subject, "message": text, "customer_name": o["customer"]["name"],
                                                "customer_email": o["customer"]["email"],
                                                "order_key": f"{o['connection_id']}:{o['external_id']}"}, "demo")
            if i in (2, 5):
                case = self.c.support.reply(tenant, case["id"], self.c.support.draft_reply(tenant, case["id"])["text"], "demo")
            if i == 5:
                case = self.c.support.close(tenant, case["id"], "demo")
            keep("case", self.c.store.put(tenant, "case", case["id"], case, at=(now - timedelta(hours=3 * i + 1)).isoformat()))

        # customer return portal with two requests on their way
        from app.commerce.portal import ReturnPortal
        portal = ReturnPortal(self.c)
        policy = portal.save_policy(tenant, {"enabled": True, "window_days": 30, "non_returnable_categories": [],
                                             "store_credit_bonus_pct": 0.1, "shop_name": "Demo Living GmbH"})
        shop_orders = [o for o in self.hub.store.orders(tenant, connections[2], limit=200)
                       if o.get("customer") and o["status"] != "Canceled"
                       and (now - datetime.fromisoformat(o["created_at"])).days >= 3]
        for o, resolution in zip(shop_orders[:2], ("store_credit", "refund")):
            try:
                result = portal.request(policy["token"], o["external_id"], o["customer"]["email"],
                                        [{"sku": o["lines"][0]["sku"], "quantity": 1, "reason": "changed_mind"}], resolution)
                for r in self.c.store.list(tenant, "return", lambda d, rma=result["rma"]: d.get("rma") == rma):
                    created.append(("return", r["id"]))
            except (KeyError, ValueError):
                pass

        self.c.store.put(tenant, "setting", "demo", {"connections": connections, "docs": created, "orders": total_orders,
                                                     "loaded_at": now.isoformat(), "loaded_by": user})
        return self.status(tenant)

    def remove(self, tenant: str) -> Dict[str, Any]:
        doc = self.c.store.find(tenant, "setting", "demo")
        if not doc:
            raise KeyError("no demo workspace is loaded")
        removed = self.c.store.delete_ids(tenant, [tuple(p) for p in doc["docs"]])
        prefixes = [f"{cid}:" for cid in doc["connections"]]
        removed += self.c.store.delete_where(tenant, "fulfilment", prefixes)
        removed += self.c.store.delete_where(tenant, "price_state", prefixes)
        for cid in doc["connections"]:
            self.hub.store.purge_connection(tenant, cid)
        self.c.inventory.purge(tenant, warehouse_ids=[i for k, i in doc["docs"] if k == "warehouse"])
        fees = self.c.store.find(tenant, "setting", "fees")
        if fees:
            fees["fees"] = {k: v for k, v in fees.get("fees", {}).items() if k not in doc["connections"]}
            self.c.store.put(tenant, "setting", "fees", fees)
        routing = self.c.store.find(tenant, "setting", "routing")
        demo_wh = {i for k, i in doc["docs"] if k == "warehouse"}
        if routing:
            routing["rules"] = [r for r in routing.get("rules", []) if r.get("warehouse_id") not in demo_wh]
            if routing.get("default_warehouse_id") in demo_wh:
                routing["default_warehouse_id"] = None
            self.c.store.put(tenant, "setting", "routing", routing)
        for setting in ("demo", "support", "return_policy", "cost_model"):
            self.c.store.delete(tenant, "setting", setting)
        return {"removed_documents": removed, "removed_connections": len(doc["connections"])}
