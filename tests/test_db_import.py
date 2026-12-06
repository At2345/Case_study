"""Import of the old file stores (var/) into the database."""
from __future__ import annotations

import json

from app.api.auth import UserStore, hash_password
from app.db.import_var import import_core
from app.db.tenants import list_tenants
from app.hub.products import HubSettings
from app.store.api_keys import ApiKeyStore, _hash


def _write_var(root):
    (root / "users.json").write_text(json.dumps({
        "danny": {"role": "planner", "tenant": "acme", "password_hash": hash_password("planner-passphrase", 1000)},
        "old": {"role": "auditor", "password_hash": hash_password("auditor-passphrase", 1000)},  # pre-tenancy record
    }))
    (root / "api_keys.json").write_text(json.dumps([
        {"id": "abcdef012345", "name": "n8n", "role": "planner", "tenant": "acme", "hash": _hash("s" * 40),
         "created_by": "root", "created_at": "2026-11-01T10:00:00+00:00", "last_used_at": None, "revoked_at": None},
    ]))
    (root / "hub").mkdir()
    (root / "hub" / "acme.json").write_text(json.dumps({"disabled": ["cover", "no-such-product"]}))


def test_core_stores_are_imported_once_and_keep_working(tmp_path, db_engine):
    _write_var(tmp_path)
    first = import_core(db_engine, tmp_path)
    assert first == {"users": {"found": 2, "imported": 2}, "api_keys": {"found": 1, "imported": 1},
                     "hub_disabled_products": {"found": 1, "imported": 1}}
    again = import_core(db_engine, tmp_path)
    assert all(r["imported"] == 0 for r in again.values())

    users = UserStore(db_engine, iterations=1000)
    assert users.authenticate("danny", "planner-passphrase") == {"username": "danny", "role": "planner", "tenant": "acme"}
    assert users.authenticate("old", "auditor-passphrase")["tenant"] == "default"
    key = ApiKeyStore(db_engine).authenticate("sopk_abcdef012345_" + "s" * 40)
    assert key["tenant"] == "acme" and key["created_at"].startswith("2026-11-01") and key["last_used_at"]
    assert HubSettings(db_engine).disabled("acme") == ["cover"]
    assert [t["id"] for t in list_tenants(db_engine)] == ["acme", "default"]


def test_an_empty_store_dir_imports_nothing(tmp_path, db_engine):
    assert all(r == {"found": 0, "imported": 0} for r in import_core(db_engine, tmp_path).values())


def test_api_key_lifecycle_in_the_database(db_engine):
    keys = ApiKeyStore(db_engine)
    created = keys.create("n8n", "planner", "acme", "root")
    assert created["key"].startswith("sopk_") and "secret_hash" not in created and "hash" not in created
    assert keys.authenticate(created["key"])["id"] == created["id"]
    assert keys.authenticate(created["key"][:-1] + ("A" if created["key"][-1] != "A" else "B")) is None
    assert [k["id"] for k in keys.list("acme")] == [created["id"]] and keys.list("other") == []
    assert keys.revoke(created["id"], "other") is False  # another tenant cannot revoke it
    assert keys.revoke(created["id"], "acme") is True and keys.revoke(created["id"], "acme") is False
    assert keys.authenticate(created["key"]) is None
