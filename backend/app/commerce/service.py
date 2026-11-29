"""Container for the commerce products, wired to the Channel Hub."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from app.commerce.crm import Crm
from app.commerce.erp import Erp
from app.commerce.store import CommerceStore


class Commerce:
    def __init__(self, path: Path, hub: Any = None) -> None:
        self.store = CommerceStore(path)
        self.hub = hub
        self.erp = Erp(self.store, hub)
        self.crm = Crm(self.store, hub)
        if hub is not None:
            hub.listeners.append(self.erp.on_channel_event)  # EDI acks, ship notices, invoices update POs
