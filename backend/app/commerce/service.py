"""Container for the commerce products, wired to the Channel Hub."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.commerce.crm import Crm
from app.commerce.erp import Erp
from app.commerce.orders import Orders
from app.commerce.pricing import Pricing
from app.commerce.profit import Profit
from app.commerce.purchasing import Purchasing
from app.commerce.store import CommerceStore


class Commerce:
    def __init__(self, path: Path, hub: Any = None) -> None:
        self.store = CommerceStore(path)
        self.hub = hub
        self.erp = Erp(self.store, hub)
        self.crm = Crm(self.store, hub)
        self.orders = Orders(self.store, hub)
        self.pricing = Pricing(self.store, hub)
        self.purchasing = Purchasing(self.store, hub, self.erp)
        self.profit = Profit(self.store, hub, self.pricing)
        if hub is not None:
            hub.listeners.append(self.erp.on_channel_event)  # EDI acks, ship notices, invoices update POs
            hub.listeners.append(self.orders.on_channel_event)  # optional auto-routing of new orders
