"""API key repository (brief 30).

Keys look like ``rk_live_<32 url-safe chars>``. Only the sha256 hex digest of the full key
is stored, plus its first 8 characters as a display prefix. The plaintext key is returned
once, by :func:`create`, and is never stored or logged.

Tenant members create, list and revoke keys through RLS (``TenantSession``). Authentication
looks keys up by hash as the service role (``ServiceSession``), because the caller's tenant
is not known until the key is found.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from ._sql import execute, one_or_none, paged_by_id
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page
from .session import ServiceSession, TenantSession

KEY_PREFIX = "rk_live_"
KEY_RANDOM_CHARS = 32
DISPLAY_PREFIX_LEN = 8
TOUCH_INTERVAL_SECONDS = 60
MAX_NAME_LEN = 200

_SCOPE_RE = re.compile(r"^[a-z][a-z_]*(:[a-z][a-z_]*)?$")
_COLS = "id, tenant_id, name, prefix, hash, scopes, created_by, created_at, last_used_at, revoked_at"
_SELECT = f"select {_COLS} from api_key"


@dataclass(frozen=True)
class ApiKey:
    id: UUID
    tenant_id: UUID
    name: str
    prefix: str
    scopes: tuple[str, ...]
    created_by: UUID | None
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    # sha256 of the key; kept out of repr so it never lands in a log line by accident.
    hash: str = field(default="", repr=False)

    @property
    def revoked(self) -> bool:
        return self.revoked_at is not None


def generate_key() -> str:
    """A new plaintext key: ``rk_live_`` + 32 url-safe random characters."""
    return KEY_PREFIX + secrets.token_urlsafe(KEY_RANDOM_CHARS)[:KEY_RANDOM_CHARS]


def hash_key(key: str) -> str:
    """sha256 hex digest of the full key (what the table stores)."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _map(r) -> ApiKey:
    return ApiKey(
        id=r.id, tenant_id=r.tenant_id, name=r.name, prefix=r.prefix,
        scopes=tuple(r.scopes or ()), created_by=r.created_by, created_at=r.created_at,
        last_used_at=r.last_used_at, revoked_at=r.revoked_at, hash=r.hash,
    )


def _validate(name: str, scopes: list[str] | tuple[str, ...]) -> tuple[str, list[str]]:
    if not isinstance(name, str) or not name.strip():
        raise StoreInvalidInput("api key name is required", details={"field": "name"})
    name = name.strip()
    if len(name) > MAX_NAME_LEN:
        raise StoreInvalidInput("api key name is too long", details={"field": "name", "max": MAX_NAME_LEN})
    if isinstance(scopes, str) or not scopes:
        raise StoreInvalidInput("api key needs at least one scope", details={"field": "scopes"})
    clean = sorted(set(scopes))
    bad = [s for s in clean if not isinstance(s, str) or not _SCOPE_RE.match(s)]
    if bad:
        raise StoreInvalidInput("invalid scope", details={"field": "scopes", "invalid": [str(b) for b in bad]})
    return name, clean


def create(s: TenantSession, name: str, scopes: list[str] | tuple[str, ...]) -> tuple[ApiKey, str]:
    """Create a key for the session's tenant. Returns (record, plaintext); show the plaintext once."""
    name, clean = _validate(name, scopes)
    key = generate_key()
    r = one_or_none(
        s,
        "insert into api_key (tenant_id, name, prefix, hash, scopes, created_by) "
        f"values (:t, :n, :p, :h, :sc, :u) returning {_COLS}",
        t=s.tenant_id, n=name, p=key[:DISPLAY_PREFIX_LEN], h=hash_key(key), sc=clean, u=s.user_id,
    )
    return _map(r), key


def get(s: TenantSession, key_id: UUID) -> ApiKey:
    r = one_or_none(s, _SELECT + " where id = :id", id=key_id)
    if r is None:
        raise StoreNotFound(f"api_key {key_id} not found", details={"table": "api_key", "id": str(key_id)})
    return _map(r)


def list(s: TenantSession, cursor: str | None = None, limit: int | None = None) -> Page[ApiKey]:  # noqa: A001
    return paged_by_id(s, "api_key", _SELECT, [], {}, cursor, limit, _map)


def revoke(s: TenantSession, key_id: UUID) -> ApiKey:
    """Revoke a key. Idempotent: revoking a revoked key keeps the first revoked_at."""
    r = one_or_none(
        s,
        f"update api_key set revoked_at = coalesce(revoked_at, now()) where id = :id returning {_COLS}",
        id=key_id,
    )
    if r is None:
        raise StoreNotFound(f"api_key {key_id} not found", details={"table": "api_key", "id": str(key_id)})
    return _map(r)


def lookup_by_hash(s: ServiceSession, key_hash: str) -> ApiKey | None:
    """Find a key by its sha256 hash, across tenants (service role). Includes revoked keys."""
    r = one_or_none(s, _SELECT + " where hash = :h", h=key_hash)
    return None if r is None else _map(r)


def touch_last_used(s: ServiceSession, key_id: UUID) -> bool:
    """Record use, at most once per minute per key. Returns True if the row was updated."""
    n = execute(
        s,
        "update api_key set last_used_at = now() where id = :id and "
        "(last_used_at is null or last_used_at < now() - make_interval(secs => :iv))",
        id=key_id, iv=TOUCH_INTERVAL_SECONDS,
    )
    return n > 0
