"""Embeddable machine and line panels (brief 117): Racklore inside the tools techs already use.

Engineers (JWT):
POST /embed/tokens                    a view-only token for one machine or one line (plaintext shown once)
GET  /embed/tokens?machine_id=|line_id=
POST /embed/tokens/{id}/revoke

The panel (embed token, no login; header X-Embed-Token, optional X-Embed-Parent = the origin framing the page):
GET  /embed/frame-policy              the CSP frame-ancestors value for the token (the web app sets the header)
GET  /embed/machine/{id}              the fault-to-fix card: open faults with meaning, manual page and PLC rung,
                                      last fixes, spares on the shelf, approved SOPs
GET  /embed/line/{id}                 the line's machines, down machines first (line tokens only)
GET  /embed/scan/{floor_token}        a scanned floor label (brief 110) -> its machine, if the token covers it

A machine token shows its machine; a line token shows the line and any machine on it. A revoked, expired or
unknown token is 401; a machine outside the token's scope is 403; a declared parent origin that is not on the
token's list is 403. The panel is read under RLS as the token's creator. View only: no route here changes
anything, and nothing is written to a CMMS, PLC or MES. Fault meaning, rung and spares come from stored, cited
facts by fixed rules; no AI on this page.
"""
from __future__ import annotations

import importlib
import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Literal, Optional, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..core.rate_limit import InMemoryTokenBucket
from ..db import get_engine, tenant_db
from ..deps import require

router = APIRouter(tags=["embed"])
log = logging.getLogger("api.embed")

TOKEN_HEADER = "X-Embed-Token"
PARENT_HEADER = "X-Embed-Parent"
MAX_RUNG_FAULTS = 3


class EmbedSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    EMBED_WEB_BASE_URL: str = ""        # the web app's origin (embed links; always allowed as a parent)
    EMBED_VIEW_PER_MIN: int = 120       # panel requests per token per minute


@lru_cache(maxsize=1)
def get_embed_settings() -> EmbedSettings:
    return EmbedSettings()


@lru_cache(maxsize=1)
def _bucket() -> InMemoryTokenBucket:
    return InMemoryTokenBucket(max_keys=10_000)


def _repo() -> Any:
    return importlib.import_module("store.embed_tokens")


# ---- schemas --------------------------------------------------------------------------------

class EmbedTokenIn(BaseModel):
    scope: Literal["machine", "line"]
    target_id: UUID = Field(description="The machine or line id")
    allowed_origins: list[str] = Field(default_factory=list, max_length=20,
                                       description="https origins that may frame the panel, e.g. https://acme.maintainx.com")
    label: Optional[str] = Field(None, max_length=200, description="Where it is used, e.g. 'MaintainX work order tab'")
    expires_in_days: int = Field(365, ge=1, le=730)


class EmbedTokenOut(BaseModel):
    id: str
    scope: Literal["machine", "line"]
    machine_id: Optional[str] = None
    line_id: Optional[str] = None
    prefix: str
    label: Optional[str] = None
    allowed_origins: list[str]
    expires_at: Optional[datetime] = None
    revoked: bool
    revoked_at: Optional[datetime] = None
    last_used_at: Optional[datetime] = None
    created_at: datetime
    embed_path: str = Field(description="Path on the web app, without the token")


class EmbedTokenCreated(EmbedTokenOut):
    token: str = Field(description="Shown once; store it in the CMMS / Teams tab URL")
    embed_url: str = Field(description="Path with the token: /embed/machine/<id>?t=<token>")


class EmbedTokenList(BaseModel):
    items: list[EmbedTokenOut]


class FramePolicyOut(BaseModel):
    frame_ancestors: str
    allowed_origins: list[str]


class EmbedRungOut(BaseModel):
    citation: str
    program: str
    routine: str
    number: int
    comment: Optional[str] = None
    text: str


class EmbedFaultOut(BaseModel):
    id: str
    title: str
    severity: int
    fault_code: Optional[str] = None
    started_at: datetime
    meaning: Optional[str] = None
    remedy: Optional[str] = None
    manual: Optional[str] = None
    page: Optional[int] = None
    quote: Optional[str] = None
    rung: Optional[EmbedRungOut] = None


class EmbedFixOut(BaseModel):
    source: Literal["incident", "work_order"]
    id: str
    title: str
    fix: str
    fault_code: Optional[str] = None
    done_at: Optional[datetime] = None


class EmbedSpareOut(BaseModel):
    catalog_number: str
    raw_catalog_number: str
    installed: int
    on_shelf: int
    locations: list[str]


class EmbedSopOut(BaseModel):
    id: str
    title: str
    kind: str
    fault_code: Optional[str] = None


class EmbedMachineRef(BaseModel):
    id: str
    name: str
    line_id: str
    line_name: str
    plant_name: str


class EmbedMachineOut(BaseModel):
    machine: EmbedMachineRef
    scope: Literal["machine", "line"]
    view_only: bool = True
    open_faults: list[EmbedFaultOut]
    fixes: list[EmbedFixOut]
    spares: list[EmbedSpareOut]
    sops: list[EmbedSopOut]
    app_path: str = Field(description="The machine in the full app (needs a login)")
    fetched_at: datetime


class EmbedBoardMachineOut(BaseModel):
    id: str
    name: str
    open_faults: int
    top_title: Optional[str] = None
    top_code: Optional[str] = None
    top_severity: Optional[int] = None
    top_started_at: Optional[datetime] = None


class EmbedLineOut(BaseModel):
    line_id: str
    line_name: str
    plant_name: str
    view_only: bool = True
    machines: list[EmbedBoardMachineOut]
    fetched_at: datetime


class EmbedScanOut(BaseModel):
    machine_id: str
    machine_name: str


# ---- mappers --------------------------------------------------------------------------------

def _s(v: Any) -> Optional[str]:
    return None if v is None else str(v)


def token_out(t: Any) -> EmbedTokenOut:
    path = f"/embed/{t.scope}/{t.machine_id if t.scope == 'machine' else t.line_id}"
    return EmbedTokenOut(id=str(t.id), scope=t.scope, machine_id=_s(t.machine_id), line_id=_s(t.line_id),
                         prefix=t.prefix, label=t.label, allowed_origins=list(t.allowed_origins),
                         expires_at=t.expires_at, revoked=t.revoked, revoked_at=t.revoked_at,
                         last_used_at=t.last_used_at, created_at=t.created_at, embed_path=path)


# ---- the panel backend (overridable in tests) -----------------------------------------------

class EmbedBackend(Protocol):
    def resolve(self, token: str) -> Any: ...
    def machine_panel(self, grant: Any, machine_id: UUID) -> Optional[dict[str, Any]]: ...
    def line_panel(self, grant: Any, line_id: UUID) -> Any: ...
    def scan(self, grant: Any, floor_token: str) -> Optional[Any]: ...


def _rung(s: Any, machine_id: UUID, tenant_id: str, code: str) -> Optional[EmbedRungOut]:
    """The first rung that sets the fault's tag, from the machine's imported program (brief 92). Best effort."""
    from rules import fault_trace as ft

    from .fault_trace import load_trace_context

    try:
        ctx = load_trace_context(s, machine_id, tenant_id, code)
        t = ft.build_fault_trace(ctx.index, code, alarm_map=ctx.alarm_map, fault_text=ctx.fault_text, tag=None,
                                 values=[], live_connected=False, formats=ctx.formats)
    except Exception as exc:  # noqa: BLE001 - no program, unreadable: the card shows no rung
        log.warning("embed_rung_unavailable", extra={"error_class": type(exc).__name__})
        return None
    if not t.setters:
        return None
    r = t.setters[0]
    return EmbedRungOut(citation=r.citation, program=r.program, routine=r.routine, number=r.number,
                        comment=r.comment, text=r.text[:500])


def build_machine_panel(s: Any, machine_id: UUID, tenant_id: str) -> dict[str, Any]:
    """Read-only: the floor card (brief 110) plus each open fault's meaning, manual page and PLC rung."""
    import store.fault_codes as fault_codes
    import store.machine_tags as machine_tags

    c = machine_tags.card(s, machine_id)
    faults = []
    for i, f in enumerate(c.open_faults):
        meaning = remedy = manual = quote = None
        page = None
        rung = None
        if f.fault_code:
            try:
                hit = next(iter(fault_codes.lookup(s, machine_id, f.fault_code)), None)
            except Exception as exc:  # noqa: BLE001 - no fault library yet
                log.warning("embed_fault_library_unavailable", extra={"error_class": type(exc).__name__})
                hit = None
            if hit is not None:
                meaning, remedy, page, quote = hit.meaning, hit.remedy, hit.page, hit.quote
                manual = getattr(hit, "document_filename", None)
            if i < MAX_RUNG_FAULTS:
                rung = _rung(s, machine_id, tenant_id, f.fault_code)
        faults.append(EmbedFaultOut(id=str(f.id), title=f.title, severity=f.severity, fault_code=f.fault_code,
                                    started_at=f.started_at, meaning=meaning, remedy=remedy, manual=manual, page=page,
                                    quote=(quote or None) and quote[:400], rung=rung))
    m = c.machine
    return {
        "machine": EmbedMachineRef(id=str(m.id), name=m.name, line_id=str(m.line_id), line_name=m.line_name,
                                   plant_name=m.plant_name),
        "open_faults": faults,
        "fixes": [EmbedFixOut(source=x.source, id=str(x.id), title=x.title, fix=x.fix, fault_code=x.fault_code,
                              done_at=x.done_at) for x in c.fixes],
        "spares": [EmbedSpareOut(catalog_number=p.catalog_number, raw_catalog_number=p.raw_catalog_number,
                                 installed=p.installed, on_shelf=p.on_shelf,
                                 locations=[f"{r}" + (f" · bin {b}" if b else "") for r, b in p.locations])
                   for p in c.spares],
        "sops": [EmbedSopOut(id=str(x.id), title=x.title, kind=x.kind, fault_code=x.fault_code) for x in c.sops],
    }


class DbEmbedBackend:
    """Token lookup as the service role, then the panel under RLS as the token's creator."""

    def resolve(self, token: str) -> Any:
        from store import service_session

        with service_session(get_engine()) as s:
            return _repo().resolve(s, token)

    def machine_panel(self, grant: Any, machine_id: UUID) -> Optional[dict[str, Any]]:
        from store import tenant_session

        with tenant_session(get_engine(), grant.tenant_id, grant.user_id) as s:
            if not _repo().in_scope(s, grant, machine_id):
                return None
            return build_machine_panel(s, machine_id, str(grant.tenant_id))

    def line_panel(self, grant: Any, line_id: UUID) -> Any:
        from store import tenant_session

        with tenant_session(get_engine(), grant.tenant_id, grant.user_id) as s:
            return _repo().line_board(s, line_id)

    def scan(self, grant: Any, floor_token: str) -> Optional[Any]:
        import store.machine_tags as machine_tags
        from store import StoreNotFound, tenant_session

        with tenant_session(get_engine(), grant.tenant_id, grant.user_id) as s:
            try:
                r = machine_tags.resolve(s, floor_token)
            except StoreNotFound:
                return None
            return r if _repo().in_scope(s, grant, r.machine_id) else None


def get_embed_backend() -> EmbedBackend:
    """Overridable in tests."""
    return DbEmbedBackend()


async def _grant(token: Optional[str], parent: Optional[str], backend: EmbedBackend) -> Any:
    """401 for a missing/unknown/revoked/expired token, 429 past the rate, 403 for a parent not on the list."""
    if not token:
        raise HTTPException(401, "Embed token required")
    repo = _repo()
    per_min = get_embed_settings().EMBED_VIEW_PER_MIN
    if per_min > 0:
        ok, retry = _bucket().take("embed:" + repo.hash_token(token)[:16], per_min, per_min / 60.0)
        if not ok:
            raise HTTPException(429, "Too many requests", headers={"Retry-After": str(max(1, int(retry)))})
    grant = await run_in_threadpool(backend.resolve, token)
    if grant is None:
        raise HTTPException(401, "This Racklore panel link is not valid (revoked, expired or unknown)")
    if not repo.parent_allowed(grant, parent, self_origin=get_embed_settings().EMBED_WEB_BASE_URL or None):
        raise HTTPException(403, "This panel may not be shown inside that site; add its origin to the embed token")
    return grant


def _no_store(response: Response, grant: Any) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex"
    response.headers["Content-Security-Policy"] = "frame-ancestors " + _repo().frame_ancestors(grant.allowed_origins)


# ---- engineer routes (JWT) ------------------------------------------------------------------

@router.post("/embed/tokens", response_model=EmbedTokenCreated, status_code=201)
def create_embed_token(body: EmbedTokenIn, principal=Depends(require("plant:write"))) -> EmbedTokenCreated:
    repo = _repo()
    expires = repo.expires_from_days(body.expires_in_days)
    with tenant_db(principal) as s:
        rec, plain = repo.create(s, scope=body.scope, target_id=body.target_id, allowed_origins=body.allowed_origins,
                                 label=body.label, expires_at=expires)
    out = token_out(rec)
    return EmbedTokenCreated(**out.model_dump(), token=plain, embed_url=f"{out.embed_path}?t={plain}")


@router.get("/embed/tokens", response_model=EmbedTokenList)
def list_embed_tokens(machine_id: Optional[UUID] = None, line_id: Optional[UUID] = None,
                      principal=Depends(require("plant:read"))) -> EmbedTokenList:
    with tenant_db(principal) as s:
        return EmbedTokenList(items=[token_out(t) for t in _repo().list_tokens(s, machine_id=machine_id,
                                                                               line_id=line_id)])


@router.post("/embed/tokens/{token_id}/revoke", response_model=EmbedTokenOut)
def revoke_embed_token(token_id: UUID, principal=Depends(require("plant:write"))) -> EmbedTokenOut:
    with tenant_db(principal) as s:
        return token_out(_repo().revoke(s, token_id))


# ---- the panel (embed token) ----------------------------------------------------------------

@router.get("/embed/frame-policy", response_model=FramePolicyOut)
async def frame_policy(response: Response, x_embed_token: Optional[str] = Header(default=None),
                       backend: EmbedBackend = Depends(get_embed_backend)) -> FramePolicyOut:
    """For the web app's proxy: the frame-ancestors value to send with the embed page."""
    grant = await _grant(x_embed_token, None, backend)
    _no_store(response, grant)
    return FramePolicyOut(frame_ancestors=_repo().frame_ancestors(grant.allowed_origins),
                          allowed_origins=list(grant.allowed_origins))


@router.get("/embed/machine/{machine_id}", response_model=EmbedMachineOut)
async def embed_machine(machine_id: UUID, response: Response, x_embed_token: Optional[str] = Header(default=None),
                        x_embed_parent: Optional[str] = Header(default=None),
                        backend: EmbedBackend = Depends(get_embed_backend)) -> EmbedMachineOut:
    grant = await _grant(x_embed_token, x_embed_parent, backend)
    panel = await run_in_threadpool(backend.machine_panel, grant, machine_id)
    if panel is None:
        raise HTTPException(403, "This panel link is for another machine or line")
    _no_store(response, grant)
    return EmbedMachineOut(**panel, scope=grant.scope, app_path=f"/machines/{machine_id}",
                           fetched_at=datetime.now(timezone.utc))


@router.get("/embed/line/{line_id}", response_model=EmbedLineOut)
async def embed_line(line_id: UUID, response: Response, x_embed_token: Optional[str] = Header(default=None),
                     x_embed_parent: Optional[str] = Header(default=None),
                     backend: EmbedBackend = Depends(get_embed_backend)) -> EmbedLineOut:
    grant = await _grant(x_embed_token, x_embed_parent, backend)
    if not _repo().line_in_scope(grant, line_id):
        raise HTTPException(403, "This panel link is for another machine or line")
    b = await run_in_threadpool(backend.line_panel, grant, line_id)
    _no_store(response, grant)
    return EmbedLineOut(line_id=str(b.line_id), line_name=b.line_name, plant_name=b.plant_name,
                        machines=[EmbedBoardMachineOut(id=str(m.id), name=m.name, open_faults=m.open_faults,
                                                       top_title=m.top_title, top_code=m.top_code,
                                                       top_severity=m.top_severity, top_started_at=m.top_started_at)
                                  for m in b.machines],
                        fetched_at=datetime.now(timezone.utc))


@router.get("/embed/scan/{floor_token}", response_model=EmbedScanOut)
async def embed_scan(floor_token: str, response: Response, x_embed_token: Optional[str] = Header(default=None),
                     backend: EmbedBackend = Depends(get_embed_backend)) -> EmbedScanOut:
    """A CMMS tablet scanned a machine's floor label: open that machine's panel if this tablet's token covers it."""
    grant = await _grant(x_embed_token, None, backend)
    r = await run_in_threadpool(backend.scan, grant, floor_token[:100])
    if r is None:
        raise HTTPException(404, "This label is not for a machine this panel covers")
    _no_store(response, grant)
    return EmbedScanOut(machine_id=str(r.machine_id), machine_name=r.machine_name)


__all__ = ["DbEmbedBackend", "EmbedMachineOut", "build_machine_panel", "get_embed_backend", "get_embed_settings",
           "router", "token_out"]
