"""Container for the commerce products, wired to the Channel Hub."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from app.commerce.catalogue import Catalogue
from app.commerce.crm import Crm
from app.commerce.demand import Demand
from app.commerce.erp import Erp
from app.commerce.insights import CustomerInsights
from app.commerce.inventory import Inventory
from app.commerce.orders import Orders
from app.commerce.pricing import Pricing
from app.commerce.profit import Profit
from app.commerce.purchasing import Purchasing
from app.commerce.returns import Returns
from app.commerce.store import CommerceStore
from app.commerce.support import Support


class Commerce:
    def __init__(self, path: Path, hub: Any = None, llm_factory: Optional[Callable[[], Any]] = None) -> None:
        llm_factory = llm_factory or (lambda: None)  # local model only (Ollama); None -> templates
        self.store = CommerceStore(path)
        self.hub = hub
        self.erp = Erp(self.store, hub)
        self.crm = Crm(self.store, hub)
        self.insights = CustomerInsights(self.store, self.crm, hub)
        self.orders = Orders(self.store, hub)
        self.pricing = Pricing(self.store, hub)
        self.purchasing = Purchasing(self.store, hub, self.erp)
        self.profit = Profit(self.store, hub, self.pricing)
        self.catalogue = Catalogue(self.store, hub, llm_factory, self.erp)
        self.returns = Returns(self.store, hub)
        self.inventory = Inventory(self.store, hub, self.orders)
        for product in (self.erp, self.orders, self.returns, self.purchasing):
            product.inventory = self.inventory
        self.demand = Demand(self.store, hub)
        self.purchasing.demand = self.demand
        self.pricing.demand, self.pricing.inventory = self.demand, self.inventory
        self.support = Support(self.store, self.orders, self.returns, llm_factory, deliver=_deliver)
        if hub is not None:
            hub.listeners.append(self.erp.on_channel_event)  # EDI acks, ship notices, invoices update POs
            hub.listeners.append(self.orders.on_channel_event)  # optional auto-routing of new orders


def _deliver(url: str, body: dict, idempotency_key: str) -> Any:
    from app.workflows import webhooks
    return webhooks.post_json(url, body, idempotency_key=idempotency_key)
