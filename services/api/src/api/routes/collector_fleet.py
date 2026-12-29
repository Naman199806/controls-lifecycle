"""A collector you never have to visit (brief 302).

Called by the collector (API key, ``ingest:write``; the tenant is the key's tenant), outbound from the plant:
POST /collector/fleet/checkin              version, applied config, last update -> newer config, signed release, request
POST /collector/fleet/diagnostics/{id}     the bundle someone asked for

Called by people: Racklore staff (scope ``admin``, every tenant) and a plant's owners and admins (their own only):
GET  /collector-fleet                      every collector: version, ring, last heartbeat, pending config
GET  /collector-fleet/{id}                 config versions and diagnostics
PUT  /collector-fleet/{id}/config          a new config version        POST .../config/{version}/revert
POST /collector-fleet/{id}/diagnostics     ask for a bundle            GET  .../diagnostics/{bundle}
PUT  /collector-fleet/{id}/ring            canary or stable (staff)
GET/POST /collector-fleet/releases         signed releases (staff)     POST .../{version}/promote | halt | pause | resume
PUT  /collector-fleet/{id}/updates         pause or resume one collector's updates (the plant's admins, staff)
The program file itself is in ``collector_releases`` (brief 331).

The collector pulls; we never connect to it. No setting can enable a write (store.collector_fleet refuses every key
outside its allow-list, and so does the collector). Releases are signed offline; the API only passes them on.
"""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from store import collector_fleet as fleet

from .. import key_lines
from ..core.auth import Principal
from ..core.permissions import ACTION_ATTR, forbidden, get_permission_resolver
from ..core.scrub import scrub_text
from ..core.telemetry_ops import OPS
from ..db import get_engine, tenant_db
from ..deps import require
from ..plant_pc import PlantPcOut, view as pc_view

router = APIRouter(tags=["collector-fleet"])
log = logging.getLogger("api.fleet")

_PEOPLE = require("plant:read")
_STAFF = require("admin")
_INGEST = require("ingest:write")


def fleet_access(principal: Principal = Depends(_PEOPLE), resolver=Depends(get_permission_resolver)) -> Principal:
    """Racklore staff, or a plant's owner or admin. An API key without ``admin`` is never a fleet manager."""
    if principal.has_scope("admin"):
        return principal
    if principal.kind == "service" or not resolver.allowed(principal, "permissions.edit"):
        raise forbidden("permissions.edit")
    return principal


setattr(fleet_access, ACTION_ATTR, "permissions.edit")          # listed as checked in the write-route inventory


def get_now() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def _sql_session(principal: Principal, *, staff: bool) -> Iterator[Any]:
    if not staff:
        with tenant_db(principal) as s:
            yield s
        return
    import store

    with store.service_session(get_engine()) as s:
        yield s


def get_session_factory() -> Any:
    """Overridable in tests."""
    return _sql_session


def get_fleet_store() -> Any:
    return fleet


def _user_id(principal: Principal) -> Optional[UUID]:
    try:
        return UUID(str(principal.user_id))
    except ValueError:
        return None


def _staff(principal: Principal) -> bool:
    return principal.has_scope("admin")


# ---- shapes ---------------------------------------------------------------------------------------------------------

class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FleetUpdateReport(_In):
    status: Literal["updated", "rolled_back", "failed"]
    version: str = Field(default="", max_length=40)
    detail: str = Field(default="", max_length=300)


class FleetCheckinIn(_In):
    site: str = Field(min_length=1, max_length=80, pattern=r"^[\w .\-/]+$")
    version: str = Field(max_length=40)
    config_version: int = Field(default=0, ge=0)
    config_error: Optional[str] = Field(default=None, max_length=300)
    update: Optional[FleetUpdateReport] = None


class FleetConfigPush(BaseModel):
    version: int
    document: dict[str, Any]


class FleetSignedRelease(BaseModel):
    manifest: str
    signature: str


class FleetCheckinOut(BaseModel):
    collector_id: UUID
    config: Optional[FleetConfigPush] = None
    release: Optional[FleetSignedRelease] = None
    diagnostics_id: Optional[UUID] = None


class FleetBundleIn(_In):
    bundle: dict[str, Any]


class FleetCollectorOut(BaseModel):
    id: UUID
    tenant_id: UUID
    tenant: str
    site: str
    version: str
    ring: Literal["canary", "stable"]
    last_heartbeat: datetime
    applied_config_version: int
    latest_config_version: int
    pending_config: bool
    config_error: Optional[str]
    update_status: Optional[str]
    update_version: Optional[str]
    update_detail: Optional[str]
    updates_paused: bool
    offered_version: Optional[str]
    key_id: Optional[UUID] = None            # brief 371: the key it checks in with
    opens_every_line: bool = False
    pc: Optional[PlantPcOut] = None          # brief 367; None = this collector has not reported its PC


class FleetCollectorPage(BaseModel):
    items: list[FleetCollectorOut]
    next_cursor: Optional[str] = None
    staff: bool


class FleetConfigOut(BaseModel):
    version: int
    document: dict[str, Any]
    note: str
    reverted_from: Optional[int]
    created_by: Optional[UUID]
    created_at: datetime


class FleetDiagnosticsOut(BaseModel):
    id: UUID
    requested_at: datetime
    received_at: Optional[datetime]
    expires_at: datetime


class FleetDetailOut(BaseModel):
    collector: FleetCollectorOut
    configs: list[FleetConfigOut]
    diagnostics: list[FleetDiagnosticsOut]


class FleetBundleOut(BaseModel):
    bundle: dict[str, Any]


class FleetConfigIn(_In):
    document: dict[str, Any]
    note: str = Field(default="", max_length=300)


class FleetRingIn(_In):
    ring: Literal["canary", "stable"]


class FleetReleaseIn(_In):
    manifest: str = Field(max_length=16_384)
    signature: str = Field(min_length=1, max_length=200)


class FleetReleaseOut(BaseModel):
    version: str
    stage: Literal["canary", "all", "halted"]
    published_at: datetime
    blockers: list[str]
    paused: bool
    hosted: bool
    file_ready: bool


class FleetUpdatesIn(_In):
    paused: bool


class FleetReleaseList(BaseModel):
    items: list[FleetReleaseOut]


def get_pc_lines(principal: Principal = Depends(fleet_access), now: datetime = Depends(get_now)
                 ) -> dict[tuple[str, str], PlantPcOut]:
    """(tenant, site) -> the plant PC's line. Its own session: a failure here leaves "not reported", not a broken page.
    Overridable in tests."""
    from store import collector_pc

    try:
        with _sql_session(principal, staff=_staff(principal)) as s:
            return {(str(r.tenant_id), r.site): pc_view(r, now) for r in collector_pc.list_rows(s)}
    except Exception as e:  # noqa: BLE001
        log.warning("the plant PC lines could not be read", extra={"error": type(e).__name__})
        return {}


def _heartbeat(c: fleet.Collector) -> datetime:
    """The newer of the last check-in and the last 60 s heartbeat (brief 291) this API instance heard."""
    beats = [b.received_at for b in OPS.heartbeats.for_tenant(str(c.tenant_id)) if b.site == c.site]
    return max([c.last_checkin_at, *beats])


def _out(c: fleet.Collector, st: Any, releases: list, pc: Optional[dict] = None) -> FleetCollectorOut:
    offered = st.offered_to(releases, c)
    return FleetCollectorOut(
        id=c.id, tenant_id=c.tenant_id, tenant=c.tenant_name, site=c.site, version=c.version, ring=c.ring,
        last_heartbeat=_heartbeat(c), applied_config_version=c.applied_config_version,
        latest_config_version=c.latest_config_version,
        pending_config=c.latest_config_version > c.applied_config_version, config_error=c.config_error,
        update_status=c.update_status, update_version=c.update_version, update_detail=c.update_detail,
        updates_paused=c.updates_paused, offered_version=offered.version if offered else None,
        pc=(pc or {}).get((str(c.tenant_id), c.site)), key_id=c.key_id, opens_every_line=c.opens_every_line)


def _config_out(v: fleet.ConfigVersion) -> FleetConfigOut:
    return FleetConfigOut(version=v.version, document=v.document, note=v.note, reverted_from=v.reverted_from,
                          created_by=v.created_by, created_at=v.created_at)


def _diag_out(d: fleet.Diagnostics) -> FleetDiagnosticsOut:
    return FleetDiagnosticsOut(id=d.id, requested_at=d.requested_at, received_at=d.received_at,
                               expires_at=d.expires_at)


# ---- the collector --------------------------------------------------------------------------------------------------

@router.post("/collector/fleet/checkin", response_model=FleetCheckinOut)
def checkin(body: FleetCheckinIn, principal: Principal = Depends(_INGEST), factory=Depends(get_session_factory),
            st=Depends(get_fleet_store)) -> FleetCheckinOut:
    with factory(principal, staff=False) as s:
        if not key_lines.site(s, principal, body.site):
            raise HTTPException(404, "Collector not found")
        c = st.check_in(s, site=body.site, version=body.version, config_version=body.config_version,
                        config_error=body.config_error, update=body.update.model_dump() if body.update else None)
        config = st.pending_config(s, c)
        release = st.offered_to(st.list_releases(s), c)
        wanted = st.pending_diagnostics(s, c)
        if key_lines.key_id(principal) is not None:
            from store import api_keys

            api_keys.note_site(s, key_lines.key_id(principal), body.site)
        document = None if config is None else config.document
        held = key_lines.lines(principal)
        if document is not None and held is not None:        # brief 371: only its own lines' signal maps
            from store import api_keys

            own = api_keys.connections_of(s, held)
            document = {**document, "signals": {k: v for k, v in (document.get("signals") or {}).items() if k in own}}
    return FleetCheckinOut(
        collector_id=c.id,
        config=FleetConfigPush(version=config.version, document=document) if config else None,
        release=FleetSignedRelease(manifest=release.manifest, signature=release.signature) if release else None,
        diagnostics_id=wanted)


def _scrub(value: Any, depth: int = 0) -> Any:
    """Second pass over a bundle the collector already redacted: a plant PC may run an old version."""
    if depth > 6:
        return "[redacted]"
    if isinstance(value, dict):
        return {str(k)[:200]: _scrub(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, depth + 1) for v in value]
    return scrub_text(value, 1000) if isinstance(value, str) else value


@router.post("/collector/fleet/diagnostics/{request_id}", status_code=204)
def upload_diagnostics(request_id: UUID, body: FleetBundleIn, principal: Principal = Depends(_INGEST),
                       factory=Depends(get_session_factory), st=Depends(get_fleet_store),
                       now: datetime = Depends(get_now)) -> None:
    if len(json.dumps(body.bundle)) > fleet.MAX_BUNDLE_BYTES:
        raise HTTPException(413, "The diagnostics bundle is larger than 1 MB")
    with factory(principal, staff=False) as s:
        if key_lines.lines(principal) is not None:
            from store import api_keys

            name = api_keys.diagnostics_site(s, request_id)
            if name is not None and not key_lines.site(s, principal, name):
                from store.errors import StoreNotFound

                raise StoreNotFound(f"diagnostics request {request_id} not found or already answered",
                                    details={"id": str(request_id)})
        st.save_diagnostics(s, request_id, _scrub(body.bundle), now=now)


# ---- releases (declared before /{collector_id}) ----------------------------------------------------------------------

def _releases(st: Any, s: Any) -> FleetReleaseList:
    canaries = st.all_collectors(s)
    return FleetReleaseList(items=[FleetReleaseOut(
        version=r.version, stage=r.stage, published_at=r.published_at,
        blockers=st.promotion_blockers(canaries, r.version) if r.stage == "canary" else [],
        paused=r.paused, hosted=r.hosted, file_ready=r.file_ready)
        for r in st.list_releases(s)])


@router.get("/collector-fleet/releases", response_model=FleetReleaseList)
def list_releases(principal: Principal = Depends(_STAFF), factory=Depends(get_session_factory),
                  st=Depends(get_fleet_store)) -> FleetReleaseList:
    with factory(principal, staff=True) as s:
        return _releases(st, s)


@router.post("/collector-fleet/releases", response_model=FleetReleaseList, status_code=201)
def publish_release(body: FleetReleaseIn, principal: Principal = Depends(_STAFF),
                    factory=Depends(get_session_factory), st=Depends(get_fleet_store)) -> FleetReleaseList:
    with factory(principal, staff=True) as s:
        st.publish_release(s, body.manifest, body.signature)
        return _releases(st, s)


@router.post("/collector-fleet/releases/{version}/promote", response_model=FleetReleaseList)
def promote_release(version: str, principal: Principal = Depends(_STAFF), factory=Depends(get_session_factory),
                    st=Depends(get_fleet_store)) -> FleetReleaseList:
    with factory(principal, staff=True) as s:
        st.set_stage(s, version, "all")
        return _releases(st, s)


@router.post("/collector-fleet/releases/{version}/halt", response_model=FleetReleaseList)
def halt_release(version: str, principal: Principal = Depends(_STAFF), factory=Depends(get_session_factory),
                 st=Depends(get_fleet_store)) -> FleetReleaseList:
    with factory(principal, staff=True) as s:
        st.set_stage(s, version, "halted")
        return _releases(st, s)


@router.post("/collector-fleet/releases/{version}/pause", response_model=FleetReleaseList)
def pause_release(version: str, principal: Principal = Depends(_STAFF), factory=Depends(get_session_factory),
                  st=Depends(get_fleet_store)) -> FleetReleaseList:
    with factory(principal, staff=True) as s:
        st.set_paused(s, version, True)
        return _releases(st, s)


@router.post("/collector-fleet/releases/{version}/resume", response_model=FleetReleaseList)
def resume_release(version: str, principal: Principal = Depends(_STAFF), factory=Depends(get_session_factory),
                   st=Depends(get_fleet_store)) -> FleetReleaseList:
    with factory(principal, staff=True) as s:
        st.set_paused(s, version, False)
        return _releases(st, s)


# ---- the fleet page -------------------------------------------------------------------------------------------------

@router.get("/collector-fleet", response_model=FleetCollectorPage)
def list_collectors(cursor: Optional[str] = None, limit: Optional[int] = Query(default=None, ge=1, le=500),
                    principal: Principal = Depends(fleet_access), factory=Depends(get_session_factory),
                    st=Depends(get_fleet_store), pc=Depends(get_pc_lines)) -> FleetCollectorPage:
    with factory(principal, staff=_staff(principal)) as s:
        page = st.list_collectors(s, cursor=cursor, limit=limit)
        releases = st.list_releases(s)
    return FleetCollectorPage(items=[_out(c, st, releases, pc) for c in page.items], next_cursor=page.next_cursor,
                              staff=_staff(principal))


def _detail(st: Any, s: Any, collector_id: UUID, now: datetime) -> FleetDetailOut:
    return FleetDetailOut(collector=_out(st.get_collector(s, collector_id), st, st.list_releases(s)),
                          configs=[_config_out(v) for v in st.list_configs(s, collector_id)],
                          diagnostics=[_diag_out(d) for d in st.list_diagnostics(s, collector_id, now=now)])


@router.get("/collector-fleet/{collector_id}", response_model=FleetDetailOut)
def get_collector(collector_id: UUID, principal: Principal = Depends(fleet_access),
                  factory=Depends(get_session_factory), st=Depends(get_fleet_store),
                  now: datetime = Depends(get_now)) -> FleetDetailOut:
    with factory(principal, staff=_staff(principal)) as s:
        return _detail(st, s, collector_id, now)


@router.put("/collector-fleet/{collector_id}/config", response_model=FleetDetailOut)
def put_config(collector_id: UUID, body: FleetConfigIn, principal: Principal = Depends(fleet_access),
               factory=Depends(get_session_factory), st=Depends(get_fleet_store),
               now: datetime = Depends(get_now)) -> FleetDetailOut:
    with factory(principal, staff=_staff(principal)) as s:
        st.publish_config(s, collector_id, body.document, note=body.note, user_id=_user_id(principal))
        return _detail(st, s, collector_id, now)


@router.post("/collector-fleet/{collector_id}/config/{version}/revert", response_model=FleetDetailOut)
def revert_config(collector_id: UUID, version: int, principal: Principal = Depends(fleet_access),
                  factory=Depends(get_session_factory), st=Depends(get_fleet_store),
                  now: datetime = Depends(get_now)) -> FleetDetailOut:
    with factory(principal, staff=_staff(principal)) as s:
        st.revert_config(s, collector_id, version, user_id=_user_id(principal))
        return _detail(st, s, collector_id, now)


@router.post("/collector-fleet/{collector_id}/diagnostics", response_model=FleetDetailOut, status_code=201)
def request_diagnostics(collector_id: UUID, principal: Principal = Depends(fleet_access),
                        factory=Depends(get_session_factory), st=Depends(get_fleet_store),
                        now: datetime = Depends(get_now)) -> FleetDetailOut:
    with factory(principal, staff=_staff(principal)) as s:
        st.request_diagnostics(s, collector_id, now=now, user_id=_user_id(principal))
        return _detail(st, s, collector_id, now)


@router.get("/collector-fleet/{collector_id}/diagnostics/{diagnostics_id}", response_model=FleetBundleOut)
def get_diagnostics(collector_id: UUID, diagnostics_id: UUID, principal: Principal = Depends(fleet_access),
                    factory=Depends(get_session_factory), st=Depends(get_fleet_store),
                    now: datetime = Depends(get_now)) -> FleetBundleOut:
    with factory(principal, staff=_staff(principal)) as s:
        return FleetBundleOut(bundle=st.get_bundle(s, collector_id, diagnostics_id, now=now))


@router.put("/collector-fleet/{collector_id}/ring", response_model=FleetDetailOut)
def put_ring(collector_id: UUID, body: FleetRingIn, principal: Principal = Depends(_STAFF),
             factory=Depends(get_session_factory), st=Depends(get_fleet_store),
             now: datetime = Depends(get_now)) -> FleetDetailOut:
    with factory(principal, staff=True) as s:
        st.set_ring(s, collector_id, body.ring, _user_id(principal))
        return _detail(st, s, collector_id, now)


@router.put("/collector-fleet/{collector_id}/updates", response_model=FleetDetailOut)
def put_updates(collector_id: UUID, body: FleetUpdatesIn, principal: Principal = Depends(fleet_access),
                factory=Depends(get_session_factory), st=Depends(get_fleet_store),
                now: datetime = Depends(get_now)) -> FleetDetailOut:
    with factory(principal, staff=_staff(principal)) as s:
        st.set_updates_paused(s, collector_id, body.paused, _user_id(principal))
        return _detail(st, s, collector_id, now)
