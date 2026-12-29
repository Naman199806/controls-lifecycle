"""Lineside HMI integration (brief 91): alarm maps, alarm history, watch list, view tokens, the HMI view.

Engineers (JWT):
POST  /machines/{id}/hmi/alarm-maps                 upload an HMI alarm configuration export -> proposed rows
GET   /machines/{id}/hmi/alarm-maps                 the map (status filter, cursor paged)
GET   /machines/{id}/hmi/alarm-maps/review          counts + fault codes the fault-code library does not know
POST  /machines/{id}/hmi/alarm-maps/confirm         a person confirms rows (all proposed, or the ids given)
PATCH /machines/{id}/hmi/alarm-maps/{row_id}        a person sets the fault code an alarm means
POST  /machines/{id}/hmi/alarm-history              upload an HMI alarm log CSV -> closed downtime events
GET   /machines/{id}/hmi/settings  PUT ...          auto-open incident on a new live fault (default on)
GET   /machines/{id}/hmi/tokens   POST ...          view-only HMI tokens (plaintext shown once)
POST  /machines/{id}/hmi/tokens/{token_id}/revoke
POST  /machines/{id}/hmi/sticker.pdf                printable QR sticker (makes a token labelled "QR sticker")
GET   /machines/{id}/hmi/view                       the HMI view, for a signed-in user (preview)
GET   /machines/{id}/live-watch   POST ...          the live watch list (brief 92 adds through store.live_watch)

Collectors (API key, ingest:write):
GET   /collector/watchlist?machine_id=              tags to subscribe on top of the configured map
GET   /collector/alarm-map?machine_id=              confirmed alarm map rows to decode alarm words

Lineside HMI (view token, no login):
GET   /hmi/view/{machine_id}                        header X-HMI-Token; the token's own machine only

Read-only toward plant systems: nothing here writes to an HMI, PLC or OPC UA server, and the HMI view has
no action that changes anything. Fault meaning, first checks, spares and "seen before" come from stored,
confirmed facts by fixed rules; no AI on this page.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Literal, Optional, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..core.rate_limit import InMemoryTokenBucket
from .. import key_lines
from ..db import get_engine, tenant_db
from ..deps import read_upload, require

router = APIRouter(tags=["hmi"])
log = logging.getLogger("api.hmi")

CONFIG_MAX_BYTES = 10 * 1024 * 1024
LOG_MAX_BYTES = 25 * 1024 * 1024
REFRESH_SECONDS = 5
TOKEN_HEADER = "X-HMI-Token"
_URL = re.compile(r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?(/[A-Za-z0-9._~\-/]*)?$")

Status = Literal["proposed", "confirmed"]
Reason = Literal["fault_trace", "hmi", "manual"]


class HmiApiSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    HMI_WEB_BASE_URL: str = ""          # where the web app is reached from the plant (QR links); else the Origin
    HMI_VIEW_PER_MIN: int = 60          # view requests per token per minute (the page polls every 5 s)


@lru_cache(maxsize=1)
def get_hmi_settings() -> HmiApiSettings:
    return HmiApiSettings()


@lru_cache(maxsize=1)
def _bucket() -> InMemoryTokenBucket:
    return InMemoryTokenBucket(max_keys=10_000)


# ---- schemas ---------------------------------------------------------------------------------------

class AlarmRowOut(BaseModel):
    id: UUID
    alarm_number: str
    alarm_text: str
    fault_code: str
    tag: Optional[str]
    bit: Optional[int]
    trigger: str
    trigger_value: Optional[str]
    severity: Optional[int]
    source_file: str
    source_format: str
    source_row: Optional[int]
    status: Status
    confirmed_at: Optional[datetime]


class AlarmMapPage(BaseModel):
    items: list[AlarmRowOut]
    next_cursor: Optional[str] = None


class HmiBadRow(BaseModel):
    row: int
    reason: str


class MapReviewOut(BaseModel):
    total: int
    proposed: int
    confirmed: int
    matched: int = Field(description="Fault codes with a confirmed fault-code library entry")
    unmatched_codes: list[str] = Field(description="Fault codes the library does not know yet")


class AlarmMapUploadOut(BaseModel):
    format: str
    created: int
    updated: int
    unchanged: int
    bad_rows: list[HmiBadRow]
    review: MapReviewOut


class HmiConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: Optional[list[UUID]] = Field(default=None, max_length=20_000, description="Omit to confirm every proposed row")


class HmiConfirmOut(BaseModel):
    confirmed: int
    review: MapReviewOut


class HmiFaultCodeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fault_code: str = Field(min_length=1, max_length=100)


class HmiHistoryOut(BaseModel):
    format: str
    intervals: int
    imported: int
    still_active: int
    unmapped: list[str]
    bad_rows: list[HmiBadRow]
    naive_times: bool = Field(description="Times had no UTC offset and no tz was given: read as UTC")


class HmiSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto_open_incident: bool


class HmiSettingsOut(BaseModel):
    machine_id: UUID
    auto_open_incident: bool
    incidents_available: bool = Field(description="False until brief 88's incidents are installed")


class HmiTokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Optional[str] = Field(default=None, max_length=200)


class HmiTokenOut(BaseModel):
    id: UUID
    machine_id: UUID
    prefix: str
    label: Optional[str]
    created_at: datetime
    last_used_at: Optional[datetime]
    revoked_at: Optional[datetime]


class HmiTokenCreated(HmiTokenOut):
    token: str = Field(description="Shown once. View-only, this machine only, revocable")
    view_path: str = Field(description="Open <web origin><view_path> on the HMI")


class HmiTokenList(BaseModel):
    items: list[HmiTokenOut]


class HmiStickerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    web_base_url: Optional[str] = Field(default=None, max_length=200,
                                        description="Web app origin as seen from the plant; default HMI_WEB_BASE_URL")


class LiveWatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tags: list[str] = Field(min_length=1, max_length=200)
    reason: Reason = "manual"
    ttl_minutes: Optional[int] = Field(default=None, ge=1, le=60 * 24 * 30)


class LiveWatchOut(BaseModel):
    tag: str
    reason: Reason
    expires_at: Optional[datetime]
    created_at: datetime
    last_value: Optional[float] = None
    last_ts: Optional[datetime] = None
    unit: Optional[str] = None


class LiveWatchList(BaseModel):
    machine_id: UUID
    items: list[LiveWatchOut]


class CollectorAlarm(BaseModel):
    alarm_number: str
    alarm_text: str
    fault_code: str
    tag: Optional[str]
    bit: Optional[int]
    trigger: str
    trigger_value: Optional[str]
    severity: Optional[int]


class CollectorAlarmMap(BaseModel):
    machine_id: UUID
    items: list[CollectorAlarm]


class HmiFaultOut(BaseModel):
    code: str
    meaning: Optional[str]
    first_checks: list[str] = Field(description="Likely causes from the confirmed fault-code library, in order")
    remedy: Optional[str]
    manual: Optional[str]
    page: Optional[int]


class HmiSpareOut(BaseModel):
    catalog_number: str
    on_shelf: int
    locations: list[str]
    lifecycle: Optional[str]


class HmiSeenBeforeOut(BaseModel):
    count: int
    last_at: Optional[datetime]
    last_minutes: Optional[float]
    fixes: list[str]


class HmiIncidentOut(BaseModel):
    id: UUID
    title: str
    status: str
    started_at: datetime
    url: Optional[str] = Field(description="Absolute link to continue on a phone (null without a web origin)")
    qr: Optional[list[str]] = Field(description="QR code modules for `url`, one string of 0/1 per row")


class HmiViewOut(BaseModel):
    machine_id: UUID
    machine_name: str
    line_name: Optional[str]
    state: Optional[str]
    state_since: Optional[datetime]
    last_seen: Optional[datetime]
    fault_code: Optional[str]
    alarm_text: Optional[str]
    faults: list[HmiFaultOut]
    spares: list[HmiSpareOut]
    seen_before: Optional[HmiSeenBeforeOut]
    open_incident: Optional[HmiIncidentOut]
    notes: list[str]
    refresh_seconds: int = REFRESH_SECONDS
    generated_at: datetime
    read_only: bool = True


# ---- helpers ---------------------------------------------------------------------------------------

def qr_modules(text: str) -> list[str]:
    """QR code (error correction M) as rows of '0'/'1', quiet zone not included. Deterministic."""
    from reportlab.graphics.barcode import qrencoder as q

    code = q.QRCode(None, q.QRErrorCorrectLevel.M)
    code.addData(text)
    code.make()
    n = code.getModuleCount()
    return ["".join("1" if code.isDark(r, c) else "0" for c in range(n)) for r in range(n)]


def _base_url(explicit: Optional[str], origin: Optional[str]) -> Optional[str]:
    for cand in (explicit, get_hmi_settings().HMI_WEB_BASE_URL, origin):
        if cand and _URL.match(cand.strip()):
            return cand.strip().rstrip("/")
    return None


def _row_out(r: Any) -> AlarmRowOut:
    return AlarmRowOut(id=r.id, alarm_number=r.alarm_number, alarm_text=r.alarm_text, fault_code=r.fault_code,
                       tag=r.tag, bit=r.bit, trigger=r.trigger, trigger_value=r.trigger_value, severity=r.severity,
                       source_file=r.source_file, source_format=r.source_format, source_row=r.source_row,
                       status=r.status, confirmed_at=r.confirmed_at)


def _review_out(rv: Any) -> MapReviewOut:
    return MapReviewOut(total=rv.total, proposed=rv.proposed, confirmed=rv.confirmed, matched=rv.matched,
                        unmatched_codes=list(rv.unmatched_codes))


def _token_out(t: Any) -> dict:
    return dict(id=t.id, machine_id=t.machine_id, prefix=t.prefix, label=t.label, created_at=t.created_at,
                last_used_at=t.last_used_at, revoked_at=t.revoked_at)


def _bad_rows(rows: list[dict]) -> list[HmiBadRow]:
    return [HmiBadRow(row=int(b.get("row") or 0), reason=str(b.get("reason"))) for b in rows[:200]]


def view_out(v: Any, base_url: Optional[str]) -> HmiViewOut:
    inc = None
    if v.open_incident is not None:
        url = f"{base_url}/incidents/{v.open_incident.id}" if base_url else None
        inc = HmiIncidentOut(id=v.open_incident.id, title=v.open_incident.title, status=v.open_incident.status,
                              started_at=v.open_incident.started_at, url=url, qr=qr_modules(url) if url else None)
    seen = None
    if v.seen_before is not None:
        seen = HmiSeenBeforeOut(count=v.seen_before.count, last_at=v.seen_before.last_at,
                             last_minutes=v.seen_before.last_minutes, fixes=list(v.seen_before.fixes))
    return HmiViewOut(
        machine_id=v.machine_id, machine_name=v.machine_name, line_name=v.line_name, state=v.state,
        state_since=v.state_since, last_seen=v.last_seen, fault_code=v.fault_code, alarm_text=v.alarm_text,
        faults=[HmiFaultOut(code=f.code, meaning=f.meaning, first_checks=list(f.causes), remedy=f.remedy,
                              manual=f.manual, page=f.page) for f in v.faults],
        spares=[HmiSpareOut(catalog_number=x.catalog_number, on_shelf=x.on_shelf, locations=list(x.locations),
                         lifecycle=x.lifecycle) for x in v.spares],
        seen_before=seen, open_incident=inc, notes=list(v.notes), generated_at=datetime.now(timezone.utc))


def render_sticker(machine_name: str, line_name: Optional[str], url: str, prefix: str) -> bytes:
    """One 100 x 70 mm label: machine, QR to the HMI view, how to revoke. reportlab, no network."""
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    w, h = 100 * mm, 70 * mm
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(w, h), invariant=1)
    c.setTitle(f"HMI QR sticker - {machine_name}")
    c.setFont("Helvetica-Bold", 13)
    c.drawString(5 * mm, h - 10 * mm, machine_name[:40])
    c.setFont("Helvetica", 8)
    if line_name:
        c.drawString(5 * mm, h - 15 * mm, line_name[:60])
    c.setFont("Helvetica-Bold", 10)
    c.drawString(5 * mm, h - 24 * mm, "Fault? Scan for help.")
    c.setFont("Helvetica", 7.5)
    for i, line in enumerate(("Current fault, first checks,", "spares on the shelf and", "the open incident.",
                              "View only: changes nothing.")):
        c.drawString(5 * mm, h - (30 + 4 * i) * mm, line)
    c.setFont("Helvetica", 6)
    c.drawString(5 * mm, 5 * mm, f"Token {prefix}... revoke in machine settings > HMI")
    size = 48 * mm
    qr = QrCodeWidget(url, barLevel="M")
    x0, y0, x1, y1 = qr.getBounds()
    d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    d.add(qr)
    renderPDF.draw(d, c, w - size - 4 * mm, (h - size) / 2)
    c.showPage()
    c.save()
    return buf.getvalue()


# ---- engineers: alarm maps -------------------------------------------------------------------------

@router.post("/machines/{machine_id}/hmi/alarm-maps", response_model=AlarmMapUploadOut)
async def upload_alarm_map(machine_id: UUID, request: Request,
                           principal=Depends(require("plant:write"))) -> AlarmMapUploadOut:
    filename, data, _ = await read_upload(request, CONFIG_MAX_BYTES)
    return await run_in_threadpool(_upload_map_sync, principal, machine_id, filename, data)


def _upload_map_sync(principal, machine_id: UUID, filename: str, data: bytes) -> AlarmMapUploadOut:
    from parser.hmi import parse_alarm_config
    from store import alarm_maps

    result = parse_alarm_config(data, filename=filename)          # PARSER_HMI_INVALID -> 422, nothing stored
    with tenant_db(principal) as s:
        saved = alarm_maps.save_map(s, machine_id, filename, result)
        rv = alarm_maps.review(s, machine_id)
    log.info("hmi alarm map imported", extra={"machine_id": str(machine_id), "format": result.format,
                                               "rows_created": saved.created, "rows_updated": saved.updated})
    return AlarmMapUploadOut(format=result.format, created=saved.created, updated=saved.updated,
                             unchanged=saved.unchanged, bad_rows=_bad_rows(saved.bad_rows), review=_review_out(rv))


@router.get("/machines/{machine_id}/hmi/alarm-maps", response_model=AlarmMapPage)
def list_alarm_map(machine_id: UUID, status: Optional[Status] = None, cursor: Optional[str] = None,
                   limit: Optional[int] = Query(default=None, ge=1, le=500),
                   principal=Depends(require("plant:read"))) -> AlarmMapPage:
    from store import alarm_maps

    with tenant_db(principal) as s:
        page = alarm_maps.list_map(s, machine_id, status=status, cursor=cursor, limit=limit)
    return AlarmMapPage(items=[_row_out(r) for r in page.items], next_cursor=page.next_cursor)


@router.get("/machines/{machine_id}/hmi/alarm-maps/review", response_model=MapReviewOut)
def review_alarm_map(machine_id: UUID, principal=Depends(require("plant:read"))) -> MapReviewOut:
    from store import alarm_maps, machines

    with tenant_db(principal) as s:
        machines.get(s, machine_id)
        return _review_out(alarm_maps.review(s, machine_id))


@router.post("/machines/{machine_id}/hmi/alarm-maps/confirm", response_model=HmiConfirmOut)
def confirm_alarm_map(machine_id: UUID, body: HmiConfirmIn, principal=Depends(require("plant:write"))) -> HmiConfirmOut:
    from store import alarm_maps

    with tenant_db(principal) as s:
        n = alarm_maps.confirm(s, machine_id, body.ids)
        rv = alarm_maps.review(s, machine_id)
    return HmiConfirmOut(confirmed=n, review=_review_out(rv))


@router.patch("/machines/{machine_id}/hmi/alarm-maps/{row_id}", response_model=AlarmRowOut)
def set_alarm_fault_code(machine_id: UUID, row_id: UUID, body: HmiFaultCodeIn,
                         principal=Depends(require("plant:write"))) -> AlarmRowOut:
    from store import StoreNotFound, alarm_maps

    with tenant_db(principal) as s:
        if alarm_maps.get_row(s, row_id).machine_id != machine_id:
            raise StoreNotFound("alarm map row not found for this machine", details={"table": "alarm_map"})
        return _row_out(alarm_maps.set_fault_code(s, row_id, body.fault_code))


# ---- engineers: alarm history ----------------------------------------------------------------------

@router.post("/machines/{machine_id}/hmi/alarm-history", response_model=HmiHistoryOut)
async def upload_alarm_history(machine_id: UUID, request: Request,
                               principal=Depends(require("plant:write"))) -> HmiHistoryOut:
    filename, data, fields = await read_upload(request, LOG_MAX_BYTES, fields=("tz",))
    return await run_in_threadpool(_history_sync, principal, machine_id, filename, data, fields.get("tz") or None)


def _history_sync(principal, machine_id: UUID, filename: str, data: bytes, tz: Optional[str]) -> HmiHistoryOut:
    from parser.hmi import alarm_intervals, parse_alarm_log
    from store import alarm_maps

    log_ = parse_alarm_log(data, tz=tz)
    intervals = alarm_intervals(log_)
    with tenant_db(principal) as s:
        res = alarm_maps.import_history(s, machine_id, filename, intervals)
    return HmiHistoryOut(format=log_.format, intervals=res.intervals, imported=res.imported,
                      still_active=res.still_active, unmapped=list(res.unmapped), bad_rows=_bad_rows(log_.bad_rows),
                      naive_times=log_.naive_times)


# ---- engineers: settings and tokens ----------------------------------------------------------------

def _settings_out(st: Any) -> HmiSettingsOut:
    from store import alarm_maps
    return HmiSettingsOut(machine_id=st.machine_id, auto_open_incident=st.auto_open_incident,
                       incidents_available=alarm_maps.incidents_module() is not None)


@router.get("/machines/{machine_id}/hmi/settings", response_model=HmiSettingsOut)
def get_hmi_machine_settings(machine_id: UUID, principal=Depends(require("plant:read"))) -> HmiSettingsOut:
    from store import alarm_maps

    with tenant_db(principal) as s:
        return _settings_out(alarm_maps.get_settings(s, machine_id))


@router.put("/machines/{machine_id}/hmi/settings", response_model=HmiSettingsOut)
def put_hmi_machine_settings(machine_id: UUID, body: HmiSettingsIn,
                             principal=Depends(require("plant:write"))) -> HmiSettingsOut:
    from store import alarm_maps

    with tenant_db(principal) as s:
        return _settings_out(alarm_maps.set_settings(s, machine_id, auto_open_incident=body.auto_open_incident))


@router.get("/machines/{machine_id}/hmi/tokens", response_model=HmiTokenList)
def list_hmi_tokens(machine_id: UUID, principal=Depends(require("plant:read"))) -> HmiTokenList:
    from store import alarm_maps, machines

    with tenant_db(principal) as s:
        machines.get(s, machine_id)
        return HmiTokenList(items=[HmiTokenOut(**_token_out(t)) for t in alarm_maps.list_tokens(s, machine_id)])


@router.post("/machines/{machine_id}/hmi/tokens", response_model=HmiTokenCreated, status_code=201)
def create_hmi_token(machine_id: UUID, body: HmiTokenIn, principal=Depends(require("plant:write"))) -> HmiTokenCreated:
    from store import alarm_maps

    with tenant_db(principal) as s:
        t, plain = alarm_maps.create_token(s, machine_id, body.label)
    log.info("hmi token created", extra={"machine_id": str(machine_id), "token_id": str(t.id)})
    return HmiTokenCreated(**_token_out(t), token=plain, view_path=f"/hmi/{machine_id}?t={plain}")


@router.post("/machines/{machine_id}/hmi/tokens/{token_id}/revoke", response_model=HmiTokenOut)
def revoke_hmi_token(machine_id: UUID, token_id: UUID, principal=Depends(require("plant:write"))) -> HmiTokenOut:
    from store import StoreNotFound, alarm_maps

    with tenant_db(principal) as s:
        if not any(t.id == token_id for t in alarm_maps.list_tokens(s, machine_id)):
            raise StoreNotFound("hmi token not found for this machine", details={"table": "hmi_view_token"})
        t = alarm_maps.revoke_token(s, token_id)
    log.info("hmi token revoked", extra={"machine_id": str(machine_id), "token_id": str(token_id)})
    return HmiTokenOut(**_token_out(t))


@router.post("/machines/{machine_id}/hmi/sticker.pdf", response_class=Response,
             responses={200: {"content": {"application/pdf": {}}}})
def hmi_sticker(machine_id: UUID, body: HmiStickerIn, origin: Optional[str] = Header(default=None),
                principal=Depends(require("plant:write"))) -> Response:
    from store import alarm_maps, lines, machines

    base = _base_url(body.web_base_url, origin)
    if base is None:
        raise HTTPException(422, "Give web_base_url (the web app address as seen from the plant) "
                                 "or set HMI_WEB_BASE_URL")
    with tenant_db(principal) as s:
        m = machines.get(s, machine_id)
        line = lines.get(s, m.line_id).name
        t, plain = alarm_maps.create_token(s, machine_id, "QR sticker")
    pdf = render_sticker(m.name, line, f"{base}/hmi/{machine_id}?t={plain}", t.prefix)
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="hmi-sticker-{machine_id}.pdf"', "Cache-Control": "no-store"})


@router.get("/machines/{machine_id}/hmi/view", response_model=HmiViewOut)
def preview_hmi_view(machine_id: UUID, origin: Optional[str] = Header(default=None),
                     principal=Depends(require("plant:read"))) -> HmiViewOut:
    from store import alarm_maps

    with tenant_db(principal) as s:
        v = alarm_maps.view(s, machine_id)
    return view_out(v, _base_url(None, origin))


# ---- engineers: live watch list --------------------------------------------------------------------

def _watch_list(s: Any, machine_id: UUID) -> LiveWatchList:
    from store import live_watch

    tags = live_watch.list(s, machine_id)
    latest = live_watch.latest_values(s, machine_id, [w.tag for w in tags]) if tags else {}
    items = []
    for w in tags:
        lv = latest.get(w.tag)
        items.append(LiveWatchOut(tag=w.tag, reason=w.reason, expires_at=w.expires_at, created_at=w.created_at,
                              last_value=lv.value if lv else None, last_ts=lv.ts if lv else None,
                              unit=lv.unit if lv else None))
    return LiveWatchList(machine_id=machine_id, items=items)


@router.get("/machines/{machine_id}/live-watch", response_model=LiveWatchList)
def get_live_watch(machine_id: UUID, principal=Depends(require("plant:read"))) -> LiveWatchList:
    from store import machines

    with tenant_db(principal) as s:
        machines.get(s, machine_id)
        return _watch_list(s, machine_id)


@router.post("/machines/{machine_id}/live-watch", response_model=LiveWatchList)
def add_live_watch(machine_id: UUID, body: LiveWatchIn, principal=Depends(require("plant:write"))) -> LiveWatchList:
    from store import live_watch

    with tenant_db(principal) as s:
        live_watch.add(s, machine_id, body.tags, body.reason, ttl_minutes=body.ttl_minutes)
        return _watch_list(s, machine_id)


# ---- collectors ------------------------------------------------------------------------------------

@router.get("/collector/watchlist", response_model=LiveWatchList)
def collector_watchlist(machine_id: UUID, principal=Depends(require("ingest:write"))) -> LiveWatchList:
    from store import live_watch, machines

    with tenant_db(principal) as s:
        key_lines.machine(s, principal, machine_id)
        machines.get(s, machine_id)
        tags = live_watch.list(s, machine_id)
    return LiveWatchList(machine_id=machine_id, items=[LiveWatchOut(tag=w.tag, reason=w.reason, expires_at=w.expires_at,
                                                            created_at=w.created_at) for w in tags])


@router.get("/collector/alarm-map", response_model=CollectorAlarmMap)
def collector_alarm_map(machine_id: UUID, principal=Depends(require("ingest:write"))) -> CollectorAlarmMap:
    from store import alarm_maps, machines

    with tenant_db(principal) as s:
        key_lines.machine(s, principal, machine_id)
        machines.get(s, machine_id)
        defs = alarm_maps.confirmed_defs(s, machine_id)
    return CollectorAlarmMap(machine_id=machine_id, items=[CollectorAlarm(
        alarm_number=a.number, alarm_text=a.text, fault_code=a.fault_code, tag=a.tag, bit=a.bit, trigger=a.trigger,
        trigger_value=a.trigger_value, severity=a.severity) for a in defs])


# ---- the lineside HMI (view token) -----------------------------------------------------------------

class ViewBackend(Protocol):
    def resolve(self, token: str) -> Any: ...
    def view(self, grant: Any) -> Any: ...


class DbViewBackend:
    """Token lookup as the service role, then the view under RLS as the token's creator."""

    def resolve(self, token: str) -> Any:
        from store import alarm_maps, service_session

        with service_session(get_engine()) as s:
            return alarm_maps.resolve_token(s, token)

    def view(self, grant: Any) -> Any:
        from store import alarm_maps, tenant_session

        with tenant_session(get_engine(), grant.tenant_id, grant.user_id) as s:
            return alarm_maps.view(s, grant.machine_id)


def get_view_backend() -> ViewBackend:
    """Overridable in tests."""
    return DbViewBackend()


@router.get("/hmi/view/{machine_id}", response_model=HmiViewOut)
async def hmi_view(machine_id: UUID, response: Response, x_hmi_token: Optional[str] = Header(default=None),
                   origin: Optional[str] = Header(default=None),
                   backend: ViewBackend = Depends(get_view_backend)) -> HmiViewOut:
    if not x_hmi_token:
        raise HTTPException(401, "HMI token required")
    from store import alarm_maps

    per_min = get_hmi_settings().HMI_VIEW_PER_MIN
    if per_min > 0:
        ok, retry = _bucket().take("hmi:" + alarm_maps.hash_token(x_hmi_token)[:16], per_min, per_min / 60.0)
        if not ok:
            raise HTTPException(429, "Too many requests", headers={"Retry-After": str(max(1, int(retry)))})
    grant = await run_in_threadpool(backend.resolve, x_hmi_token)
    if grant is None:
        raise HTTPException(401, "HMI token not valid (revoked or unknown)")
    if UUID(str(grant.machine_id)) != machine_id:
        raise HTTPException(403, "This HMI token is for another machine")
    v = await run_in_threadpool(backend.view, grant)
    response.headers["Cache-Control"] = "no-store"
    return view_out(v, _base_url(None, origin))


__all__ = ["HmiViewOut", "get_hmi_settings", "get_view_backend", "qr_modules", "render_sticker", "router", "view_out"]
