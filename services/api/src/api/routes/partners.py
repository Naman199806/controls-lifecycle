"""Partner integrations (brief 114): Copia (PLC code) and SPARETECH (spare-part master data). Read-only toward both.

Connections (the company's owners and admins, brief 392):
GET    /partners                          connections of the tenant + what can connect + documentation sources
POST   /partners                          connect (or reconnect) one partner with a token or a host-secret name
GET    /partners/{id}                     one connection (status, last sync, counts, waiting for review)
POST   /partners/{id}/sync                sync now: a `sync_partner` job (202 + job_id)
DELETE /partners/{id}                     disconnect: stop syncing, delete the stored token; links stay

Links and review (Copia object <-> machine; SPARETECH material <-> storeroom part):
GET    /partners/{id}/links?status=       links, paged, with machine names (`plant:read`)
GET    /partner-machine-options           machines a person can map a Copia object to (`plant:read`)
POST   /partner-links/{id}/confirm        a person confirms (Copia: the proposed or picked machine) (`review:write`)
POST   /partner-links/{id}/reject         a person rejects; a later sync never brings it back (`review:write`)

Where partner data shows (`plant:read`):
GET    /machines/{id}/copia-revisions     Copia revisions brought in for a machine (message, author, link)
GET    /plc-versions/{id}/copia           "view in Copia" for a PLC version (for a cited rung), 404 when none
GET    /storeroom-items/{id}/partner-facts    SPARETECH values for one part, each with its citation
GET    /partner-facts?catalog_number=     the same for a catalog number (spares and risk views)

A token is never returned or logged. A fixed rule proposes matches; a person confirms; SPARETECH lifecycle
text is a cited source, never a verdict (our rules decide). Nothing here calls a partner: syncs run in the worker.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from ..core.auth import Principal
from ..core.permissions import require_company_admin, staff_only
from ..db import get_engine, tenant_db
from ..deps import require
from .jobs import JobAccepted, _accept, _idem

log = logging.getLogger("api.partners")
router = APIRouter(tags=["partners"])

JOB_KIND = "sync_partner"
Partner = Literal["copia", "sparetech"]
Status = Literal["connected", "syncing", "ok", "error", "disconnected"]
LinkStatus = Literal["unmatched", "proposed", "linked", "needs_review", "confirmed", "rejected"]
REVIEW = ("proposed", "needs_review")


# ---- schemas ------------------------------------------------------------------------------------

class PartnerConnectIn(BaseModel):
    """Give exactly one of `api_key` (stored in Vault) or `secret_env` (a host secret's name)."""
    model_config = ConfigDict(extra="forbid")
    partner: Partner
    api_key: Optional[SecretStr] = Field(default=None, description="Copia: a personal access or application token. "
                                         "SPARETECH: 'client_id:client_secret'. Write-only: never returned.")
    secret_env: Optional[str] = Field(default=None, max_length=110, description="Name of a host secret holding the "
                                      "token; must start with PARTNER_")
    account_label: Optional[str] = Field(default=None, max_length=200, description="How people recognise the account")
    org: Optional[str] = Field(default=None, max_length=100, description="Copia: organization name")
    base_url: Optional[str] = Field(default=None, max_length=200, description="Copia: your instance (default https://app.copia.io)")
    environment: Optional[Literal["production", "sandbox"]] = Field(default=None, description="SPARETECH environment")
    field_map: Optional[dict[str, Optional[str]]] = Field(default=None, description="SPARETECH: our field -> export "
                                                          "attribute (manufacturer, part_number, description, "
                                                          "classification, lifecycle)")
    plants: Optional[list[str]] = Field(default=None, max_length=50, description="SPARETECH plant codes to read")
    plant_id: Optional[UUID] = Field(default=None, description="SPARETECH: match only this plant's storerooms")


class PartnerSourceOut(BaseModel):
    label: str
    url: str


class PartnerInfo(BaseModel):
    partner: Partner
    label: str
    reads: str
    key_hint: str
    sources: list[PartnerSourceOut]
    not_available: list[str] = Field(description="What the partner's published API does not offer, so we do not do it")


class PartnerConnectionOut(BaseModel):
    id: UUID
    partner: Partner
    label: str
    account_label: str
    status: Status
    scope: dict[str, Any]
    secret_source: Optional[Literal["env", "vault"]] = Field(description="Where the token lives; never the token")
    secret_env: Optional[str] = None
    last_sync_at: Optional[datetime] = None
    last_sync_started_at: Optional[datetime] = None
    last_error_code: Optional[str] = None
    last_error: Optional[str] = None
    counts: dict[str, int] = Field(default_factory=dict)
    waiting_for_review: int = 0
    connected_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class PartnerConnectionPage(BaseModel):
    items: list[PartnerConnectionOut]
    next_cursor: Optional[str] = None
    partners: list[PartnerInfo]
    vault_available: bool


class PartnerLinkOut(BaseModel):
    id: UUID
    connection_id: UUID
    partner: Partner
    object_kind: Literal["device", "repo", "material"]
    partner_ref: str
    partner_name: Optional[str] = None
    machine_id: Optional[UUID] = None
    machine_name: Optional[str] = None
    storeroom_item_id: Optional[UUID] = None
    status: LinkStatus
    match_score: Optional[float] = None
    match_reason: Optional[str] = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    last_revision: Optional[str] = None
    last_revision_at: Optional[datetime] = None
    decided_at: Optional[datetime] = None
    label: str = Field(description="Rule proposal or person's decision, in words")


class LinkPage(BaseModel):
    items: list[PartnerLinkOut]
    next_cursor: Optional[str] = None


class MachineOption(BaseModel):
    id: UUID
    name: str


class MachineOptions(BaseModel):
    items: list[MachineOption]


class PartnerConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine_id: Optional[UUID] = Field(default=None, description="Copia: the machine, when not the proposed one")


class PartnerRevisionOut(BaseModel):
    id: UUID
    machine_id: UUID
    revision: str
    message: Optional[str] = None
    author: Optional[str] = None
    committed_at: Optional[datetime] = None
    url: Optional[str] = Field(default=None, description="View in Copia")
    status: Literal["imported", "no_program", "parse_failed"]
    detail: Optional[str] = None
    plc_version_id: Optional[UUID] = None
    plc_change_id: Optional[UUID] = None
    created_at: datetime


class RevisionPage(BaseModel):
    items: list[PartnerRevisionOut]
    next_cursor: Optional[str] = None


class FactOut(BaseModel):
    link_id: UUID
    storeroom_item_id: UUID
    status: Literal["linked", "confirmed"]
    manufacturer: Optional[str] = None
    part_number: Optional[str] = None
    catalog_number: Optional[str] = None
    description: Optional[str] = None
    classification: Optional[str] = None
    lifecycle: Optional[str] = Field(default=None, description="SPARETECH's words, shown as a cited source. Our "
                                     "lifecycle rules still decide the verdict.")
    material_number: Optional[str] = None
    source: str = "SPARETECH"
    citation: str
    source_url: str
    note: str = "Source: SPARETECH. Shown for reference; our own rules decide lifecycle and compatibility."


class FactList(BaseModel):
    items: list[FactOut]


# ---- partner catalogue (from their published docs; see docs/integrations/*.md) --------------------

def partner_infos() -> list[PartnerInfo]:
    from integrations import copia, sparetech

    return [
        PartnerInfo(partner="copia", label=copia.LABEL,
                    reads="Repositories, DeviceLink devices and their backups (program files, commit message, author)",
                    key_hint="A Copia personal access or application token with repository, site, project and job read",
                    sources=[PartnerSourceOut(label=f"Copia API {copia.SPEC_VERSION} (OpenAPI)", url=copia.SPEC_URL),
                             PartnerSourceOut(label="Copia API overview", url=copia.OVERVIEW_URL)],
                    not_available=["Webhooks we can receive: Copia's API creates Azure DevOps webhooks only, and the "
                                   "generic webhook's payload is not documented, so we sync on a schedule",
                                   "File download for a source-control commit: map the DeviceLink device to get program files"]),
        PartnerInfo(partner="sparetech", label=sparetech.LABEL,
                    reads="Cleaned material data from creation, change and extension intents (never confirmed or rejected by us)",
                    key_hint="client_id:client_secret from SPARETECH (one token is requested per sync)",
                    sources=[PartnerSourceOut(label=f"SPARETECH {sparetech.SPEC_TITLE} {sparetech.SPEC_VERSION}", url=sparetech.DOC_URL)],
                    not_available=["Reading the full material master: the Sync API documents no read endpoint for it, "
                                   "so records come from intents",
                                   "A lifecycle / obsolescence or classification field: map one only if your export "
                                   "mapping carries it", "Storerooms and webhooks"]),
    ]


LABELS = {"copia": "Copia", "sparetech": "SPARETECH"}
LINK_LABEL = {"unmatched": "No match yet · pick a machine", "proposed": "Rule proposal · needs a person",
              "linked": "Matched by catalog number", "needs_review": "Conflict · needs a person",
              "confirmed": "Confirmed by a person", "rejected": "Rejected by a person"}


def _conn_out(c: Any, waiting: int = 0) -> PartnerConnectionOut:
    return PartnerConnectionOut(
        id=c.id, partner=c.partner, label=LABELS.get(c.partner, c.partner), account_label=c.account_label,
        status=c.status, scope=c.scope, secret_source=c.secret_source, secret_env=c.secret_env,
        last_sync_at=c.last_sync_at, last_sync_started_at=c.last_sync_started_at, last_error_code=c.last_error_code,
        last_error=c.last_error, counts={k: int(v) for k, v in (c.counts or {}).items() if isinstance(v, (int, float))},
        waiting_for_review=waiting, connected_at=c.created_at, updated_at=c.updated_at)


def _link_out(x: Any, names: Optional[dict] = None) -> PartnerLinkOut:
    return PartnerLinkOut(id=x.id, connection_id=x.connection_id, partner=x.partner, object_kind=x.object_kind,
                   partner_ref=x.partner_ref, partner_name=x.partner_name, machine_id=x.machine_id,
                   machine_name=(names or {}).get(x.machine_id),
                   storeroom_item_id=x.storeroom_item_id, status=x.status, match_score=x.match_score,
                   match_reason=x.match_reason, attributes=x.attributes, last_revision=x.last_revision,
                   last_revision_at=x.last_revision_at, decided_at=x.decided_at, label=LINK_LABEL[x.status])


def _rev_out(r: Any) -> PartnerRevisionOut:
    return PartnerRevisionOut(id=r.id, machine_id=r.machine_id, revision=r.revision, message=r.message, author=r.author,
                       committed_at=r.committed_at, url=r.url, status=r.status, detail=r.detail,
                       plc_version_id=r.plc_version_id, plc_change_id=r.plc_change_id, created_at=r.created_at)


def _fact_out(f: Any) -> FactOut:
    a = f.attributes
    keep = ("manufacturer", "part_number", "catalog_number", "description", "classification", "lifecycle",
            "material_number")
    from integrations.sparetech import DOC_URL

    return FactOut(link_id=f.link_id, storeroom_item_id=f.storeroom_item_id, status=f.status,
                   **{k: a.get(k) for k in keep}, citation=a.get("citation") or "SPARETECH Sync API",
                   source_url=a.get("source_url") or DOC_URL)


def _member(request: Request) -> Principal:
    p: Principal = request.state.principal
    if p.kind != "user" or not p.user_id:
        raise HTTPException(403, "Partner connections are managed by a signed-in admin, not by an API key")
    return p


def _vault(fn):
    import store

    with store.service_session(get_engine()) as svc:
        return fn(svc)


def _partner_error(exc: Exception) -> HTTPException:
    """A partner setting the adapter refused (address, organization, credentials format, field map) -> 422."""
    return HTTPException(422, str(exc))


def _check_settings(body: PartnerConnectIn, key: str) -> tuple[str, dict[str, Any]]:
    """(account label, scope), checked by the partner adapters before anything is stored."""
    from parser.core.errors import AppError

    try:
        if body.partner == "copia":
            from integrations.copia import check_base_url, check_org

            org = check_org(body.org)
            scope: dict[str, Any] = {"org": org, "base_url": check_base_url(body.base_url)}
            return (body.account_label or org).strip(), scope
        from integrations.sparetech import check_environment, check_field_map, check_plants, split_credentials

        if key:
            split_credentials(key)
        env = check_environment(body.environment)
        scope = {"environment": env, "field_map": check_field_map(body.field_map), "plants": check_plants(body.plants),
                 "plant_id": str(body.plant_id) if body.plant_id else None}
        return (body.account_label or f"SPARETECH {env}").strip(), scope
    except AppError as exc:
        if exc.code.startswith("PARTNER_"):
            raise _partner_error(exc) from None
        raise


# ---- connections --------------------------------------------------------------------------------

@router.get("/partners", response_model=PartnerConnectionPage, dependencies=[Depends(require_company_admin())])
def list_partners(request: Request) -> PartnerConnectionPage:
    from store import partner_links as pl

    p = _member(request)
    with tenant_db(p) as s:
        items = [_conn_out(c, pl.review_count(s, c.id)) for c in pl.list_connections(s)]
    return PartnerConnectionPage(items=items, partners=partner_infos(), vault_available=_vault(pl.vault_available))


@router.post("/partners", response_model=PartnerConnectionOut, status_code=201, dependencies=[Depends(require_company_admin())])
def connect_partner(body: PartnerConnectIn, request: Request) -> PartnerConnectionOut:
    from store import partner_links as pl

    p = _member(request)
    key = body.api_key.get_secret_value().strip() if body.api_key else ""
    env = (body.secret_env or "").strip()
    if env:
        staff_only(p, "use a host secret; paste the token instead")
    if bool(key) == bool(env):
        raise HTTPException(422, "Give either the token or the name of a host secret, not both")
    label, scope = _check_settings(body, key)
    ref = pl.env_ref(env) if env else None                        # STORE_INVALID_INPUT -> 422
    if key:
        ref = _vault(lambda svc: pl.put_secret(svc, UUID(str(p.tenant_id)), body.partner, key))
    del key
    try:
        with tenant_db(p) as s:
            conn, replaced = pl.connect(s, body.partner, secret_ref=ref, account_label=label, scope=scope)
    except Exception:
        if ref and ref.startswith("vault:"):
            _vault(lambda svc: pl.drop_secret(svc, ref))
        raise
    if replaced:
        _vault(lambda svc: pl.drop_secret(svc, replaced))
    log.info("partner connected", extra={"event": "partner_connected", "partner": body.partner,
                                         "secret_source": conn.secret_source, "tenant_id": p.tenant_id})
    return _conn_out(conn)


@router.get("/partners/{connection_id}", response_model=PartnerConnectionOut, dependencies=[Depends(require_company_admin())])
def get_partner(connection_id: UUID, request: Request) -> PartnerConnectionOut:
    from store import partner_links as pl

    with tenant_db(_member(request)) as s:
        return _conn_out(pl.get(s, connection_id), pl.review_count(s, connection_id))


@router.post("/partners/{connection_id}/sync", status_code=202, response_model=JobAccepted,
             dependencies=[Depends(require_company_admin())])
async def sync_partner(connection_id: UUID, request: Request, idempotency_key: Optional[str] = Header(default=None)):
    from store import partner_links as pl

    p = _member(request)
    idem = _idem(idempotency_key)

    def check():
        with tenant_db(p) as s:
            return pl.get(s, connection_id)

    conn = await run_in_threadpool(check)
    if conn.status == "disconnected":
        raise HTTPException(409, "This partner is disconnected; connect it again first")
    if conn.status == "syncing":
        raise HTTPException(409, "A sync is already running for this partner")
    try:
        accepted = await _accept(JOB_KIND, {"connection_id": str(connection_id), "user_id": p.user_id}, idem, p.tenant_id)
    except ValueError:  # job kind not registered on this server yet
        raise HTTPException(503, "Partner syncing is not enabled on this server yet") from None
    log.info("partner sync queued", extra={"event": "partner_sync_queued", "partner": conn.partner,
                                           "job_id": accepted.job_id, "tenant_id": p.tenant_id})
    return JSONResponse(status_code=202, content=accepted.model_dump())


@router.delete("/partners/{connection_id}", response_model=PartnerConnectionOut, dependencies=[Depends(require_company_admin())])
def disconnect_partner(connection_id: UUID, request: Request) -> PartnerConnectionOut:
    from store import partner_links as pl

    p = _member(request)
    with tenant_db(p) as s:
        conn, ref = pl.disconnect(s, connection_id)
    if ref:
        _vault(lambda svc: pl.drop_secret(svc, ref))
    log.info("partner disconnected", extra={"event": "partner_disconnected", "partner": conn.partner,
                                            "tenant_id": p.tenant_id})
    return _conn_out(conn)


# ---- links and review ---------------------------------------------------------------------------

@router.get("/partners/{connection_id}/links", response_model=LinkPage)
def list_partner_links(connection_id: UUID, status: Optional[list[LinkStatus]] = Query(default=None),
                       review: bool = Query(default=False, description="Only what waits for a person"),
                       cursor: Optional[str] = None, limit: Optional[int] = Query(default=None, ge=1, le=200),
                       principal=Depends(require("plant:read"))) -> LinkPage:
    from store import partner_links as pl

    statuses = list(REVIEW) if review else (list(status) if status else None)
    with tenant_db(principal) as s:
        page = pl.list_links(s, connection_id, statuses=statuses, cursor=cursor, limit=limit)
        names = pl.machine_labels(s, [x.machine_id for x in page.items])
    return LinkPage(items=[_link_out(x, names) for x in page.items], next_cursor=page.next_cursor)


@router.get("/partner-machine-options", response_model=MachineOptions)
def partner_machine_options(principal=Depends(require("plant:read"))) -> MachineOptions:
    """Machines a person can map a Copia object to (bounded, by name)."""
    from store import partner_links as pl

    with tenant_db(principal) as s:
        return MachineOptions(items=[MachineOption(id=i, name=n) for i, n in pl.machine_names(s)])


@router.post("/partner-links/{link_id}/confirm", response_model=PartnerLinkOut)
def confirm_partner_link(link_id: UUID, body: Optional[PartnerConfirmIn] = None,
                         principal=Depends(require("review:write"))) -> PartnerLinkOut:
    from store import partner_links as pl

    with tenant_db(principal) as s:
        link = pl.confirm_link(s, link_id, machine_id=body.machine_id if body else None)
        names = pl.machine_labels(s, [link.machine_id])
    log.info("partner link confirmed", extra={"event": "partner_link_confirmed", "partner": link.partner})
    return _link_out(link, names)


@router.post("/partner-links/{link_id}/reject", response_model=PartnerLinkOut)
def reject_partner_link(link_id: UUID, principal=Depends(require("review:write"))) -> PartnerLinkOut:
    from store import partner_links as pl

    with tenant_db(principal) as s:
        link = pl.reject_link(s, link_id)
    log.info("partner link rejected", extra={"event": "partner_link_rejected", "partner": link.partner})
    return _link_out(link)


# ---- where partner data shows -------------------------------------------------------------------

@router.get("/machines/{machine_id}/copia-revisions", response_model=RevisionPage)
def machine_copia_revisions(machine_id: UUID, cursor: Optional[str] = None,
                            limit: Optional[int] = Query(default=None, ge=1, le=200),
                            principal=Depends(require("plant:read"))) -> RevisionPage:
    from store import partner_links as pl

    with tenant_db(principal) as s:
        page = pl.list_revisions(s, machine_id=machine_id, cursor=cursor, limit=limit)
    return RevisionPage(items=[_rev_out(r) for r in page.items], next_cursor=page.next_cursor)


@router.get("/plc-versions/{version_id}/copia", response_model=PartnerRevisionOut)
def plc_version_in_copia(version_id: UUID, principal=Depends(require("plant:read"))) -> PartnerRevisionOut:
    """The Copia revision a PLC version came from, so a cited rung can offer "view in Copia"."""
    from store import partner_links as pl

    with tenant_db(principal) as s:
        rev = pl.revision_for_version(s, version_id)
    if rev is None or not rev.url:
        raise HTTPException(404, "This PLC version did not come from Copia")
    return _rev_out(rev)


@router.get("/storeroom-items/{item_id}/partner-facts", response_model=FactList)
def storeroom_item_partner_facts(item_id: UUID, principal=Depends(require("plant:read"))) -> FactList:
    from store import partner_links as pl

    with tenant_db(principal) as s:
        return FactList(items=[_fact_out(f) for f in pl.facts_for_item(s, item_id)])


@router.get("/partner-facts", response_model=FactList)
def partner_facts(catalog_number: str = Query(min_length=1, max_length=100),
                  principal=Depends(require("plant:read"))) -> FactList:
    from store import partner_links as pl

    with tenant_db(principal) as s:
        return FactList(items=[_fact_out(f) for f in pl.facts_for_catalog(s, catalog_number)])


__all__ = ["JOB_KIND", "partner_infos", "router"]

# Old names, kept for imports (OpenAPI uses the prefixed names).
ConfirmIn = PartnerConfirmIn
ConnectIn = PartnerConnectIn
ConnectionOut = PartnerConnectionOut
ConnectionPage = PartnerConnectionPage
LinkOut = PartnerLinkOut
RevisionOut = PartnerRevisionOut
SourceOut = PartnerSourceOut
