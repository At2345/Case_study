"""Copy the file-based stores in STORE_DIR (default `var/`) into the database.

    python -m app.db.import_var [STORE_DIR]

Idempotent: rows that already exist in the database are kept, so running it twice changes nothing.
The files are only read, never changed or deleted. Each step of PERSISTENCE_PLAN.md adds its stores here.
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Dict

from sqlalchemy.engine import Engine

from app.api.auth import UserStore
from app.bi.tenancy import DEFAULT_TENANT
from app.hub.products import BY_ID, HubSettings
from app.store.api_keys import ApiKeyStore

log = logging.getLogger("sop.import")


def _load(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def import_core(engine: Engine, store_dir: Path) -> Dict[str, Dict[str, int]]:
    """users.json, api_keys.json and hub/<tenant>.json. Returns {store: {found, imported}}."""
    store_dir = Path(store_dir)
    report: Dict[str, Dict[str, int]] = {}

    users = UserStore(engine)
    rows = _load(store_dir / "users.json", {})
    report["users"] = {"found": len(rows), "imported": sum(
        users.import_hashed(name, u["role"], u["password_hash"], u.get("tenant", DEFAULT_TENANT))
        for name, u in rows.items())}

    keys = ApiKeyStore(engine)
    rows = _load(store_dir / "api_keys.json", [])
    report["api_keys"] = {"found": len(rows), "imported": sum(keys.import_row(r) for r in rows)}

    hub = HubSettings(engine)
    found = imported = 0
    for path in sorted((store_dir / "hub").glob("*.json")):
        tenant = path.stem
        before = set(hub.disabled(tenant))
        for product_id in _load(path, {}).get("disabled", []):
            if product_id in BY_ID:
                found += 1
                if product_id not in before:
                    hub.set_enabled(tenant, product_id, False)
                    imported += 1
    report["hub_disabled_products"] = {"found": found, "imported": imported}
    return report


def main(argv=None) -> int:
    from app.config import settings
    from app.db import make_engine
    from app.db.migrate import ensure_schema

    argv = argv if argv is not None else sys.argv[1:]
    store_dir = Path(argv[0]) if argv else settings.store_dir
    engine = make_engine()
    try:
        ensure_schema(engine)
        report = import_core(engine, store_dir)
    finally:
        engine.dispose()
    print(f"Imported from {store_dir}:")
    for name, r in report.items():
        print(f"  {name:24s} found {r['found']:5d}   new in database {r['imported']:5d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
