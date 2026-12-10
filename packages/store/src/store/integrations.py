"""CMMS integrations (MaintainX, Fiix): connection state per tenant. Read-only toward the CMMS.

The database never holds a key. `secret_ref` names where it lives:

* ``env:CMMS_...``  a host secret (environment variable) an operator set. Only names starting with
  ``CMMS_`` are accepted, so an admin cannot point a connector at another host secret (for example
  the database URL) and have it sent to a CMMS address.
* ``vault:<uuid>``  a Supabase Vault secret, written and read with the service role only.

Synced records go through the file-import repositories (`store.assets.save_import`,
`store.work_orders.save_import`), so dedupe rules and the review queue are the same as for files.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional
from uuid import UUID

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

KINDS = ("maintainx", "fiix")
STATUSES = ("connected", "syncing", "ok", "error", "disconnected")
ENV_NAME = re.compile(r"^CMMS_[A-Z0-9_]{1,100}$")
VAULT_REF = re.compile(r"^vault:[0-9a-f-]{36}$")
CONFIG_KEYS = ("base_url", "plant_id", "organization_id")   # non-secret settings only
MAX_ERROR = 500
MAX_DUE = 10_000


@dataclass(frozen=True)
class Integration:
    id: UUID
    kind: str
    status: str
    config: dict[str, Any]
    secret_ref: Optional[str]          # a reference (env name / vault id), never the key itself
    cursor: dict[str, str]
    counts: dict[str, int]
    last_sync_at: Optional[datetime]
    last_sync_started_at: Optional[datetime]
    last_error_code: Optional[str]
    last_error: Optional[str]
    last_asset_import_id: Optional[UUID]
    last_work_order_import_id: Optional[UUID]
    connected_by: Optional[UUID]
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @property
    def secret_source(self) -> Optional[str]:
        """'env' or 'vault' (or None once disconnected)."""
        return self.secret_ref.split(":", 1)[0] if self.secret_ref else None

    @property
    def secret_env(self) -> Optional[str]:
        """The environment variable name, for host-secret connections (a name, not a secret)."""
        return self.secret_ref.split(":", 1)[1] if self.secret_source == "env" else None


@dataclass(frozen=True)
class SyncTarget:
    """One connected integration for the daily sync, with a member to run it as (RLS)."""
    tenant_id: UUID
    user_id: UUID
    integration_id: UUID
    kind: str


@dataclass(frozen=True)
class SyncCounts:
    assets_read: int = 0
    assets_imported: int = 0
    assets_rejected: int = 0
    machines_created: int = 0
    machines_updated: int = 0
    needs_review: int = 0
    work_orders_read: int = 0
    work_orders_imported: int = 0
    work_orders_rejected: int = 0
    work_orders_matched: int = 0
    parts_read: int = 0
    locations_read: int = 0
    requests: int = 0
    extra: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, int]:
        d = {k: int(v) for k, v in self.__dict__.items() if k != "extra"}
        d.update({k: int(v) for k, v in self.extra.items()})
        return d


_COLS = ("id, kind, status, config, secret_ref, sync_cursor, counts, last_sync_at, last_sync_started_at, "
         "last_error_code, last_error, last_asset_import_id, last_work_order_import_id, connected_by, "
         "created_at, updated_at")


def _j(v: Any) -> dict:
    if isinstance(v, dict):
        return v
    return json.loads(v or "{}")


def _map(r) -> Integration:
    return Integration(
        id=r.id, kind=r.kind, status=r.status, config=_j(r.config), secret_ref=r.secret_ref,
        cursor=_j(r.sync_cursor), counts=_j(r.counts), last_sync_at=r.last_sync_at,
        last_sync_started_at=r.last_sync_started_at, last_error_code=r.last_error_code,
        last_error=r.last_error, last_asset_import_id=r.last_asset_import_id,
        last_work_order_import_id=r.last_work_order_import_id, connected_by=r.connected_by,
        created_at=r.created_at, updated_at=r.updated_at)


def _bad(field_: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_, **details})


def check_kind(kind: str) -> str:
    if kind not in KINDS:
        raise _bad("kind", f"unknown CMMS {kind!r}", allowed=list(KINDS))
    return kind


def env_ref(name: str) -> str:
    """'env:CMMS_...' for a host secret name. Other names are refused (see module docstring)."""
    name = (name or "").strip()
    if not ENV_NAME.match(name):
        raise _bad("secret_env", "the environment variable must be named CMMS_ followed by capitals, digits or _",
                   pattern=ENV_NAME.pattern)
    return f"env:{name}"


def _check_ref(ref: str) -> str:
    if ref.startswith("env:"):
        return env_ref(ref[4:])
    if VAULT_REF.match(ref):
        return ref
    raise _bad("secret_ref", "secret reference must be env:CMMS_... or vault:<id>")


def _clean_config(config: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in (config or {}).items():
        if k not in CONFIG_KEYS:
            raise _bad("config", f"unknown integration setting {k!r}", allowed=list(CONFIG_KEYS))
        if v in (None, ""):
            continue
        if k == "organization_id" and not re.fullmatch(r"[0-9]{1,20}", str(v).strip()):
            raise _bad("organization_id", "organization_id must be a number (MaintainX organization id)")
        if k == "plant_id":
            try:
                v = str(UUID(str(v)))
            except ValueError:
                raise _bad("plant_id", "plant_id must be a UUID") from None
        out[k] = str(v)[:300]
    return out


# ---- tenant reads / writes ------------------------------------------------------------------

def list_integrations(s: TenantSession) -> list[Integration]:
    """Every integration of the tenant (at most one per kind, so the list is bounded)."""
    return [_map(r) for r in rows(s, f"select {_COLS} from integration order by kind")]


def get(s: TenantSession, integration_id: UUID) -> Integration:
    r = one_or_none(s, f"select {_COLS} from integration where id = :id", id=integration_id)
    if r is None:
        raise StoreNotFound(f"integration {integration_id} not found",
                            details={"table": "integration", "id": str(integration_id)})
    return _map(r)


def get_by_kind(s: TenantSession, kind: str) -> Optional[Integration]:
    r = one_or_none(s, f"select {_COLS} from integration where kind = :k", k=check_kind(kind))
    return _map(r) if r else None


def connect(s: TenantSession, kind: str, *, secret_ref: str, config: Optional[Mapping[str, Any]] = None
            ) -> tuple[Integration, Optional[str]]:
    """Create or replace the tenant's connection to `kind`. Returns it and the secret reference it
    replaced (the caller drops a replaced Vault secret). The cursor restarts: a new key may be a new
    account, so the first sync reads everything again (imports dedupe, nothing is duplicated)."""
    check_kind(kind)
    ref = _check_ref(secret_ref)
    cfg = _clean_config(config)
    if "plant_id" in cfg and one_or_none(s, "select 1 from plant where id = :id", id=UUID(cfg["plant_id"])) is None:
        raise StoreNotFound(f"plant {cfg['plant_id']} not found", details={"table": "plant", "id": cfg["plant_id"]})
    old = get_by_kind(s, kind)
    r = one_or_none(
        s, f"""insert into integration (id, tenant_id, kind, status, config, secret_ref, connected_by)
               values (:id, :t, :k, 'connected', cast(:c as jsonb), :ref, :u)
               on conflict (tenant_id, kind) do update set status = 'connected', config = excluded.config,
                 secret_ref = excluded.secret_ref, connected_by = excluded.connected_by,
                 sync_cursor = '{{}}'::jsonb, last_error_code = null, last_error = null, updated_at = now()
               returning {_COLS}""",
        id=uuid7(), t=s.tenant_id, k=kind, c=json.dumps(cfg), ref=ref, u=s.user_id)
    replaced = old.secret_ref if old and old.secret_ref and old.secret_ref != ref else None
    return _map(r), replaced


def disconnect(s: TenantSession, integration_id: UUID) -> tuple[Integration, Optional[str]]:
    """Stop syncing and forget where the key is. Synced machines and work orders stay (they are
    copies the plant already reviewed). Returns the integration and the secret reference it held."""
    cur = get(s, integration_id)
    r = one_or_none(s, f"update integration set status = 'disconnected', secret_ref = null, updated_at = now() "
                       f"where id = :id returning {_COLS}", id=integration_id)
    return _map(r), cur.secret_ref


def begin_sync(s: TenantSession, integration_id: UUID, *, stale_after_s: int = 3600) -> Integration:
    """Mark a sync as running. Refused when disconnected or when another sync started less than
    `stale_after_s` ago (a crashed sync stops blocking after that)."""
    cur = get(s, integration_id)
    if cur.status == "disconnected" or not cur.secret_ref:
        raise StoreInvalidTransition("integration is disconnected; connect it again first",
                                     details={"id": str(integration_id), "from": cur.status, "to": "syncing"})
    r = one_or_none(
        s, f"""update integration set status = 'syncing', last_sync_started_at = now(), updated_at = now()
               where id = :id and (status <> 'syncing' or last_sync_started_at is null
                                   or last_sync_started_at < now() - make_interval(secs => :stale))
               returning {_COLS}""", id=integration_id, stale=int(stale_after_s))
    if r is None:
        raise StoreInvalidTransition("a sync is already running for this integration",
                                     details={"id": str(integration_id), "from": "syncing", "to": "syncing"})
    return _map(r)


def finish_sync(s: TenantSession, integration_id: UUID, *, cursor: Mapping[str, str], counts: SyncCounts,
                asset_import_id: Optional[UUID] = None, work_order_import_id: Optional[UUID] = None) -> Integration:
    """Record a successful sync: the new cursor, counts and the imports it wrote. Runs in the same
    transaction as the imports, so the cursor only advances when the records are stored."""
    get(s, integration_id)
    r = one_or_none(
        s, f"""update integration set status = case when status = 'disconnected' then status else 'ok' end,
                 sync_cursor = cast(:cur as jsonb), counts = cast(:cnt as jsonb), last_sync_at = now(),
                 last_error_code = null, last_error = null,
                 last_asset_import_id = coalesce(:ai, last_asset_import_id),
                 last_work_order_import_id = coalesce(:wi, last_work_order_import_id), updated_at = now()
               where id = :id returning {_COLS}""",
        id=integration_id, cur=json.dumps(dict(cursor)), cnt=json.dumps(counts.to_dict()),
        ai=asset_import_id, wi=work_order_import_id)
    return _map(r)


def fail_sync(s: TenantSession, integration_id: UUID, code: str, message: str) -> Integration:
    """Record a failed sync (error code + a short message with no key or response body)."""
    get(s, integration_id)
    r = one_or_none(
        s, f"""update integration set status = case when status = 'disconnected' then status else 'error' end,
                 last_error_code = :code, last_error = :msg, updated_at = now()
               where id = :id returning {_COLS}""",
        id=integration_id, code=(code or "UNKNOWN")[:64], msg=(message or "")[:MAX_ERROR])
    return _map(r)


# ---- service role: schedule and secrets ------------------------------------------------------

def due(svc: ServiceSession, limit: int = MAX_DUE) -> list[SyncTarget]:
    """Every connected integration, with a member to sync as: the admin who connected it while still
    a member, else a tenant owner. For the daily beat."""
    got = rows(svc, """
        select i.id, i.tenant_id, i.kind,
               coalesce((select m.user_id from tenant_member m where m.tenant_id = i.tenant_id
                         and m.user_id = i.connected_by),
                        (select m.user_id from tenant_member m where m.tenant_id = i.tenant_id
                         and m.role = 'owner' order by m.user_id limit 1)) as user_id
        from integration i where i.status <> 'disconnected' and i.secret_ref is not null
        order by i.tenant_id, i.kind limit :n""", n=max(1, min(int(limit), MAX_DUE)))
    return [SyncTarget(tenant_id=r.tenant_id, user_id=r.user_id, integration_id=r.id, kind=r.kind)
            for r in got if r.user_id is not None]


def vault_available(svc: ServiceSession) -> bool:
    """True when Supabase Vault is installed (vault.create_secret exists)."""
    r = one_or_none(svc, "select to_regprocedure('vault.create_secret(text, text, text)') is not null as ok")
    return bool(r and r.ok)


def put_secret(svc: ServiceSession, tenant_id: UUID, kind: str, value: str) -> str:
    """Store a key in Supabase Vault; returns 'vault:<id>'. Refused when Vault is not installed."""
    check_kind(kind)
    if not value or not value.strip():
        raise _bad("api_key", "the key is empty")
    if not vault_available(svc):
        raise StoreInvalidInput("Supabase Vault is not available here; set the key as a host secret "
                                "(an environment variable named CMMS_...) and connect with its name",
                                details={"field": "api_key", "vault": False})
    r = one_or_none(svc, "select vault.create_secret(:v, :n, :d) as id", v=value.strip(),
                    n=f"cmms:{tenant_id}:{kind}:{uuid7()}", d=f"{kind} API key (read-only connector)")
    return f"vault:{r.id}"


def drop_secret(svc: ServiceSession, ref: Optional[str]) -> None:
    """Delete a Vault secret we created. Host secrets (env:) are the operator's: left alone."""
    if ref and VAULT_REF.match(ref) and vault_available(svc):
        execute(svc, "delete from vault.secrets where id = :id", id=UUID(ref.split(":", 1)[1]))


def resolve_secret(svc: Optional[ServiceSession], ref: Optional[str], environ: Mapping[str, str]) -> str:
    """The key behind a reference. `environ` is passed in (libraries never read env themselves).
    Raises StoreInvalidInput (field secret_ref) when the key is not where the reference says."""
    if not ref:
        raise _bad("secret_ref", "integration has no key; connect it again")
    if ref.startswith("env:"):
        name = env_ref(ref[4:])[4:]
        value = environ.get(name)
        if not value:
            raise _bad("secret_ref", f"host secret {name} is not set on this server", env=name)
        return value
    if VAULT_REF.match(ref) and svc is not None:
        r = one_or_none(svc, "select decrypted_secret from vault.decrypted_secrets where id = :id",
                        id=UUID(ref.split(":", 1)[1]))
        if r is None or not r.decrypted_secret:
            raise _bad("secret_ref", "the stored key is missing from Vault; connect again")
        return r.decrypted_secret
    raise _bad("secret_ref", "secret reference must be env:CMMS_... or vault:<id>")


__all__ = [
    "CONFIG_KEYS", "ENV_NAME", "KINDS", "STATUSES", "Integration", "SyncCounts", "SyncTarget", "begin_sync",
    "check_kind", "connect", "disconnect", "drop_secret", "due", "env_ref", "fail_sync", "finish_sync", "get",
    "get_by_kind", "list_integrations", "put_secret", "resolve_secret", "vault_available",
]
