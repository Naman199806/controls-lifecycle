"""Read-only CMMS integrations (brief 81): MaintainX and Fiix. Scope `admin`, signed-in members only.

GET    /integrations                  connections of the tenant (status, last sync, counts) + what can connect
POST   /integrations                  connect (or reconnect) one CMMS with a key or a host-secret name
GET    /integrations/{id}             one connection
POST   /integrations/{id}/sync        sync now: a `sync_cmms` job (202 + job_id)
DELETE /integrations/{id}             disconnect: stop syncing, delete the stored key; synced records stay

Keys: an admin either pastes a key (stored in Supabase Vault when the database has it) or names a
host secret (an environment variable CMMS_... an operator set). The database keeps only a reference;
no response ever contains a key and nothing logs one. Keys are only ever sent to the vendor's own
address (`parser.cmms.check_base_url`). We never write to a CMMS: the connectors only read.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr

from ..core.auth import Principal
from ..db import get_engine, tenant_db
from ..deps import require
from .jobs import JobAccepted, _accept, _idem

log = logging.getLogger("api.integrations")
router = APIRouter(dependencies=[Depends(require("admin"))], tags=["integrations"])

JOB_KIND = "sync_cmms"
Kind = Literal["maintainx", "fiix"]
Status = Literal["connected", "syncing", "ok", "error", "disconnected"]
SecretSource = Literal["env", "vault"]


# ---- schemas ------------------------------------------------------------------------------

class ConnectIn(BaseModel):
    """Give exactly one of `api_key` (stored in Vault) or `secret_env` (a host secret's name)."""
    kind: Kind
    api_key: Optional[SecretStr] = Field(default=None, description="MaintainX API key, or for Fiix "
                                         "'appKey:accessKey:secretKey'. Write-only: never returned.")
    secret_env: Optional[str] = Field(default=None, max_length=105, description="Name of a host secret "
                                      "(environment variable) holding the key; must start with CMMS_")
    base_url: Optional[str] = Field(default=None, max_length=200, description="Fiix only: https://<company>.macmms.com")
    plant_id: Optional[UUID] = Field(default=None, description="Plant for synced machines; default 'Asset register'")


class KindOut(BaseModel):
    kind: Kind
    label: str
    needs_base_url: bool
    key_hint: str


class IntegrationOut(BaseModel):
    id: UUID
    kind: Kind
    label: str
    status: Status
    base_url: Optional[str] = None
    plant_id: Optional[UUID] = None
    secret_source: Optional[SecretSource] = Field(description="Where the key lives; the key itself is never returned")
    secret_env: Optional[str] = Field(default=None, description="Host secret name, for env-backed connections")
    last_sync_at: Optional[datetime] = None
    last_sync_started_at: Optional[datetime] = None
    last_error_code: Optional[str] = None
    last_error: Optional[str] = None
    counts: dict[str, int] = Field(default_factory=dict, description="What the last successful sync read and stored")
    synced_until: Optional[str] = Field(default=None, description="Work orders are read from here on next sync")
    last_asset_import_id: Optional[UUID] = None
    last_work_order_import_id: Optional[UUID] = None
    connected_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class IntegrationPage(BaseModel):
    items: list[IntegrationOut]
    next_cursor: Optional[str] = None
    kinds: list[KindOut]
    vault_available: bool = Field(description="True when pasted keys can be stored in Supabase Vault")


KINDS_OUT = [
    KindOut(kind="maintainx", label="MaintainX", needs_base_url=False,
            key_hint="API key from MaintainX Settings > Integrations > API keys (read access is enough)"),
    KindOut(kind="fiix", label="Fiix", needs_base_url=True,
            key_hint="appKey:accessKey:secretKey from Fiix Settings > API applications"),
]
LABELS = {k.kind: k.label for k in KINDS_OUT}


def _out(i: Any) -> IntegrationOut:
    return IntegrationOut(
        id=i.id, kind=i.kind, label=LABELS.get(i.kind, i.kind), status=i.status, base_url=i.config.get("base_url"),
        plant_id=i.config.get("plant_id"), secret_source=i.secret_source, secret_env=i.secret_env,
        last_sync_at=i.last_sync_at, last_sync_started_at=i.last_sync_started_at,
        last_error_code=i.last_error_code, last_error=i.last_error,
        counts={k: int(v) for k, v in (i.counts or {}).items() if isinstance(v, (int, float))},
        synced_until=(i.cursor or {}).get("work_orders"), last_asset_import_id=i.last_asset_import_id,
        last_work_order_import_id=i.last_work_order_import_id, connected_at=i.created_at, updated_at=i.updated_at)


def _member(request: Request) -> Principal:
    """Integrations are managed by a signed-in member (RLS runs as them); never by a key."""
    p: Principal = request.state.principal
    if p.kind != "user" or not p.user_id:
        raise HTTPException(403, "Integrations are managed by a signed-in admin, not by an API key")
    return p


def _vault(fn):
    import store

    with store.service_session(get_engine()) as svc:
        return fn(svc)


# ---- routes -------------------------------------------------------------------------------

@router.get("/integrations", response_model=IntegrationPage)
def list_integrations(request: Request) -> IntegrationPage:
    from store import integrations

    p = _member(request)
    with tenant_db(p) as s:
        items = integrations.list_integrations(s)
    return IntegrationPage(items=[_out(i) for i in items], kinds=KINDS_OUT,
                           vault_available=_vault(integrations.vault_available))


@router.post("/integrations", response_model=IntegrationOut, status_code=201)
def connect_integration(body: ConnectIn, request: Request) -> IntegrationOut:
    from parser.cmms import check_base_url
    from store import integrations

    p = _member(request)
    key = body.api_key.get_secret_value().strip() if body.api_key else ""
    env = (body.secret_env or "").strip()
    if bool(key) == bool(env):
        raise HTTPException(422, "Give either the API key or the name of a host secret, not both")
    base_url = check_base_url(body.kind, body.base_url)        # PARSER_CMMS_REQUEST_REFUSED -> 422
    ref = integrations.env_ref(env) if env else None              # STORE_INVALID_INPUT -> 422
    config: dict[str, Any] = {"base_url": base_url, "plant_id": str(body.plant_id) if body.plant_id else None}
    if key:
        if body.kind == "fiix":
            from parser.cmms import split_credentials
            split_credentials(key)                                # PARSER_CMMS_AUTH (422 here) when malformed
        ref = _vault(lambda svc: integrations.put_secret(svc, UUID(str(p.tenant_id)), body.kind, key))
    del key
    try:
        with tenant_db(p) as s:
            integ, replaced = integrations.connect(s, body.kind, secret_ref=ref, config=config)
    except Exception:
        if ref and ref.startswith("vault:"):                      # do not leave an orphan secret
            _vault(lambda svc: integrations.drop_secret(svc, ref))
        raise
    if replaced:
        _vault(lambda svc: integrations.drop_secret(svc, replaced))
    log.info("integration connected", extra={"event": "integration_connected", "integration_kind": body.kind,
                                             "secret_source": integ.secret_source, "tenant_id": p.tenant_id})
    return _out(integ)


@router.get("/integrations/{integration_id}", response_model=IntegrationOut)
def get_integration(integration_id: UUID, request: Request) -> IntegrationOut:
    from store import integrations

    with tenant_db(_member(request)) as s:
        return _out(integrations.get(s, integration_id))


@router.post("/integrations/{integration_id}/sync", status_code=202, response_model=JobAccepted)
async def sync_integration(integration_id: UUID, request: Request,
                           idempotency_key: Optional[str] = Header(default=None)):
    from store import integrations

    p = _member(request)
    idem = _idem(idempotency_key)

    def check():
        with tenant_db(p) as s:
            return integrations.get(s, integration_id)

    integ = await run_in_threadpool(check)
    if integ.status == "disconnected":
        raise HTTPException(409, "This integration is disconnected; connect it again first")
    if integ.status == "syncing":
        raise HTTPException(409, "A sync is already running for this integration")
    try:
        accepted = await _accept(JOB_KIND, {"integration_id": str(integration_id), "user_id": p.user_id},
                                 idem, p.tenant_id)
    except ValueError:  # job kind not registered on this server yet
        raise HTTPException(503, "Syncing is not enabled on this server yet") from None
    log.info("integration sync queued", extra={"event": "integration_sync_queued", "integration_kind": integ.kind,
                                               "job_id": accepted.job_id, "tenant_id": p.tenant_id})
    return JSONResponse(status_code=202, content=accepted.model_dump())


@router.delete("/integrations/{integration_id}", response_model=IntegrationOut)
def disconnect_integration(integration_id: UUID, request: Request) -> IntegrationOut:
    from store import integrations

    p = _member(request)
    with tenant_db(p) as s:
        integ, ref = integrations.disconnect(s, integration_id)
    if ref:
        _vault(lambda svc: integrations.drop_secret(svc, ref))
    log.info("integration disconnected", extra={"event": "integration_disconnected", "integration_kind": integ.kind,
                                                "tenant_id": p.tenant_id})
    return _out(integ)


__all__ = ["JOB_KIND", "router"]
