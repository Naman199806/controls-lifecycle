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

from . import audit
from ._sql import execute, one_or_none, paged_by_id, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page
from .session import ServiceSession, TenantSession

KEY_PREFIX = "rk_live_"
KEY_RANDOM_CHARS = 32
DISPLAY_PREFIX_LEN = 8
TOUCH_INTERVAL_SECONDS = 60
MAX_NAME_LEN = 200
MAX_KEY_LINES = 200
SENT_DAYS = 30

_SCOPE_RE = re.compile(r"^[a-z][a-z_]*(:[a-z][a-z_]*)?$")
_COLS = "id, tenant_id, name, prefix, hash, scopes, created_by, created_at, last_used_at, revoked_at, line_ids"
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
    # Brief 371: the lines a collector key serves. None = every line.
    line_ids: tuple[UUID, ...] | None = None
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
        line_ids=None if r.line_ids is None else tuple(r.line_ids),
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


def _lines(s: TenantSession, line_ids) -> list:
    """The named lines, each one of this company's. A key tied to lines names at least one."""
    clean = [*dict.fromkeys(line_ids or ())]
    if not clean or len(clean) > MAX_KEY_LINES:
        raise StoreInvalidInput(f"name between 1 and {MAX_KEY_LINES} lines", details={"field": "line_ids"})
    for line_id in clean:
        if one_or_none(s, "select 1 from line where id = :l and tenant_id = :t", l=line_id, t=s.tenant_id) is None:
            raise StoreNotFound("Line not found", details={"table": "line"})
    return clean


def create(s: TenantSession, name: str, scopes: list[str] | tuple[str, ...],
           line_ids: tuple[UUID, ...] | None = None) -> tuple[ApiKey, str]:
    """Create a key for the session's tenant. Returns (record, plaintext); show the plaintext once."""
    name, clean = _validate(name, scopes)
    lines = None if line_ids is None else _lines(s, line_ids)
    key = generate_key()
    r = one_or_none(
        s,
        "insert into api_key (tenant_id, name, prefix, hash, scopes, created_by, line_ids) "
        f"values (:t, :n, :p, :h, :sc, :u, cast(:li as uuid[])) returning {_COLS}",
        t=s.tenant_id, n=name, p=key[:DISPLAY_PREFIX_LEN], h=hash_key(key), sc=clean, u=s.user_id, li=lines,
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


def set_lines(s: TenantSession, key_id: UUID, line_ids: tuple[UUID, ...]) -> ApiKey:
    """Tie a key to these lines (or change them). Takes effect on the next request; audited with the person.
    There is no way back to "every line"."""
    before = get(s, key_id)
    if before.revoked:
        raise StoreInvalidInput("this key is revoked", details={"field": "key"})
    lines = _lines(s, line_ids)
    execute(s, "update api_key set line_ids = cast(:li as uuid[]) where id = :id", li=lines, id=key_id)
    audit.record(s, "api_key.lines_changed", target_table="api_key", target_id=str(key_id), detail={
        "from": None if before.line_ids is None else [str(x) for x in before.line_ids],
        "to": [str(x) for x in lines]})
    return get(s, key_id)


def note_sent(s: TenantSession, key_id: UUID, line_id: UUID) -> None:
    """This key sent values for this line. Written at most once an hour per line."""
    execute(s, "insert into api_key_line_sent (tenant_id, key_id, line_id) values (:t, :k, :l) "
               "on conflict (key_id, line_id) do update set last_at = now() "
               "where api_key_line_sent.last_at < now() - interval '1 hour'", t=s.tenant_id, k=key_id, l=line_id)


def sent_lines(s: TenantSession, key_ids: tuple[UUID, ...]) -> dict[UUID, tuple[UUID, ...]]:
    """Per key, the lines it really sent for in the last 30 days."""
    out: dict[UUID, tuple[UUID, ...]] = {}
    for r in rows(s, "select key_id, line_id from api_key_line_sent where key_id = any(:k) and "
                     "last_at > now() - make_interval(days => :d) order by key_id, line_id",
                  k=[*key_ids], d=SENT_DAYS):
        out[r.key_id] = (*out.get(r.key_id, ()), r.line_id)
    return out


def note_job(s: TenantSession, key_id: UUID, job_id: str) -> None:
    execute(s, "insert into api_key_job (tenant_id, job_id, key_id) values (:t, :j, :k) on conflict do nothing",
            t=s.tenant_id, j=job_id, k=key_id)


def sent_job(s: TenantSession, key_id: UUID, job_id: str) -> bool:
    return one_or_none(s, "select 1 from api_key_job where key_id = :k and job_id = :j",
                       k=key_id, j=job_id) is not None


def may_use_site(s: TenantSession, key_id: UUID, line_ids: frozenset[str], site: str) -> bool:
    """May this tied key speak for the plant PC ``site``? A new site or one with no key yet: yes. Its own: yes.
    Another key's: only when that key's lines are all among this one's, or it was revoked and they share a line."""
    other = one_or_none(s, "select k.id, k.line_ids, k.revoked_at from fleet_collector c "
                           "join api_key k on k.id = c.key_id where c.tenant_id = :t and c.site = :s",
                        t=s.tenant_id, s=site)
    if other is None or other.id == key_id:
        return True
    theirs = None if other.line_ids is None else {str(x) for x in other.line_ids}
    if theirs is None:
        return other.revoked_at is not None
    return theirs <= line_ids or (other.revoked_at is not None and bool(theirs & line_ids))


def note_site(s: TenantSession, key_id: UUID, site: str) -> None:
    execute(s, "update fleet_collector set key_id = :k where tenant_id = :t and site = :s "
               "and key_id is distinct from :k", k=key_id, t=s.tenant_id, s=site)


def connections_of(s: TenantSession, line_ids: frozenset[str]) -> set[str]:
    return {str(r.id) for r in rows(s, "select id from connection where tenant_id = :t and "
                                       "line_id = any(cast(:l as uuid[]))", t=s.tenant_id, l=sorted(line_ids))}


def diagnostics_site(s: TenantSession, request_id: UUID) -> str | None:
    """The plant PC a diagnostics request was made of."""
    r = one_or_none(s, "select c.site from fleet_diagnostics d join fleet_collector c on c.id = d.collector_id "
                       "where d.id = :i and d.tenant_id = :t", i=request_id, t=s.tenant_id)
    return None if r is None else r.site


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
