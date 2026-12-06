"""Users, password hashing and JWT handling (NF-02)."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
import uuid
from typing import Any, Dict, Optional

import jwt
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from app.bi.tenancy import DEFAULT_TENANT, TenantError, normalise
from app.db.schema import users as users_table
from app.db.tenants import ensure_tenant
from app.models.enums import Role

MIN_SECRET_LENGTH = 32
MIN_PASSWORD_LENGTH = 10
DEFAULT_ITERATIONS = 240_000
ALGORITHM = "HS256"


class TokenError(Exception):
    pass


def hash_password(password: str, iterations: int = DEFAULT_ITERATIONS) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iters, salt_hex, digest_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


class UserStore:
    """Users in the `users` table (username, tenant, role, password hash). Passwords are never stored in
    clear text. The store also hands its engine to the rest of the app (`create_app`)."""

    def __init__(self, engine: Engine, iterations: int = DEFAULT_ITERATIONS) -> None:
        self.engine = engine
        self.iterations = iterations
        self._dummy_hash = hash_password(secrets.token_hex(8), iterations)

    def add_user(self, username: str, role: str, password: str,
                 tenant: str = DEFAULT_TENANT) -> None:
        """Create the user, or replace role, tenant and password of an existing one."""
        if role not in {r.value for r in Role}:
            raise ValueError(f"role must be one of {[r.value for r in Role]}")
        if len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(f"password must have at least {MIN_PASSWORD_LENGTH} characters")
        username = (username or "").strip()
        if not username:
            raise ValueError("username is required")
        values = {"username": username, "role": role, "password_hash": hash_password(password, self.iterations)}
        with self.engine.begin() as conn:
            values["tenant_id"] = ensure_tenant(conn, tenant)
            stmt = insert(users_table).values(**values)
            conn.execute(stmt.on_conflict_do_update(
                index_elements=[users_table.c.username],
                set_={"role": stmt.excluded.role, "tenant_id": stmt.excluded.tenant_id,
                      "password_hash": stmt.excluded.password_hash, "updated_at": func.now()}))

    def import_hashed(self, username: str, role: str, password_hash: str, tenant: str = DEFAULT_TENANT) -> bool:
        """Insert a user with an existing hash (migration from users.json). Existing users are kept."""
        with self.engine.begin() as conn:
            tenant_id = ensure_tenant(conn, tenant)
            inserted = conn.execute(insert(users_table).values(
                username=username, role=role, tenant_id=tenant_id, password_hash=password_hash,
            ).on_conflict_do_nothing().returning(users_table.c.username)).first()
        return inserted is not None

    def authenticate(self, username: str, password: str) -> Optional[Dict[str, str]]:
        with self.engine.connect() as conn:
            user = conn.execute(select(users_table).where(users_table.c.username == username)).mappings().first()
        # verify against a dummy hash for unknown users so timing does not reveal valid usernames
        ok = verify_password(password, user["password_hash"] if user else self._dummy_hash)
        if not (user and ok):
            return None
        return {"username": username, "role": user["role"], "tenant": user["tenant_id"]}

    def __len__(self) -> int:
        with self.engine.connect() as conn:
            return int(conn.execute(select(func.count()).select_from(users_table)).scalar_one())


def make_token(secret: str, username: str, role: str, minutes: int = 480, *,
               tenant: str = DEFAULT_TENANT) -> str:
    if len(secret) < MIN_SECRET_LENGTH:
        raise ValueError(f"JWT secret must have at least {MIN_SECRET_LENGTH} characters")
    now = int(time.time())
    claims = {"sub": username, "role": role, "tenant": normalise(tenant),
              "iat": now, "exp": now + minutes * 60, "jti": uuid.uuid4().hex}
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def decode_token(secret: str, token: str) -> Dict[str, Any]:
    try:
        claims = jwt.decode(token, secret, algorithms=[ALGORITHM],
                            options={"require": ["exp", "sub", "role", "tenant"]})
    except jwt.PyJWTError as exc:
        raise TokenError(str(exc)) from exc
    if claims["role"] not in {r.value for r in Role}:
        raise TokenError("unknown role")
    try:
        claims["tenant"] = normalise(claims["tenant"])
    except TenantError as exc:
        raise TokenError(str(exc)) from exc
    return claims
