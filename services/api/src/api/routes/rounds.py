"""Operator rounds (brief 218): clean, inspect, lubricate, tighten, from the floor phone.

GET  /plants/{id}/rounds                 the approved rounds with checkpoints, schedule and the periods of the next two days
PUT  /rounds/{section_id}/schedule       per shift, daily or weekly, and the team that does it
POST /rounds/sync                        finished rounds from the phone's outbox (retry-safe by client_id; per-item result)
GET  /plants/{id}/rounds/compliance      done / late / skipped per round and team, abnormal findings per machine
POST /rounds/trends/link                 tie a repeating finding to a ticket or a project
GET  /rounds/photos/{ref}                a preview of a photo of what good looks like, or of a finding

The template is a controlled line-book section (type ``rounds``): it is written and approved through /book. Fixed rules
only (``store.rounds_rules``), no AI. Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import base64
import logging
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import BaseModel, Field

from ..area_scope import AREA_DESCRIPTION, scope_of
from ..db import tenant_db
from ..deps import require
from .floor import EXT_TYPE, PHOTO_REF_RE
from .ticket_files import make_preview

router = APIRouter(tags=["rounds"])
log = logging.getLogger("api.rounds")
READ = Depends(require("plant:read"))
WRITE = Depends(require("plant:write"))
MAX_BATCH = 50


class RoundTeam(BaseModel):
    id: UUID
    name: str


class RoundCheckpoint(BaseModel):
    id: str
    label: str
    type: Literal["ok", "reading", "photo", "choice"]
    machine_id: Optional[UUID] = None
    machine_name: str = ""
    area: str = ""
    unit: str = ""
    min: Optional[float] = None
    max: Optional[float] = None
    choices: list[str] = []
    normal: list[str] = []
    good_photo: Optional[str] = None


class RoundPeriod(BaseModel):
    start: datetime
    end: datetime
    late_until: datetime
    finished_at: Optional[datetime] = None


class RoundSchedule(BaseModel):
    frequency: Literal["shift", "daily", "weekly"]
    team_id: Optional[UUID] = None
    tz: str = "UTC"


class RoundOut(BaseModel):
    section_id: UUID
    title: str
    version: int
    page_kind: Literal["line", "machine"]
    line_id: UUID
    line_name: str
    machine_ids: list[UUID]
    schedule: Optional[RoundSchedule] = None
    checkpoints: list[RoundCheckpoint]
    periods: list[RoundPeriod]


class RoundsOut(BaseModel):
    teams: list[RoundTeam]
    rounds: list[RoundOut]


class ScheduleIn(BaseModel):
    frequency: Literal["shift", "daily", "weekly"]
    team_id: Optional[UUID] = None
    tz: str = Field("UTC", min_length=1, max_length=60)


class AnswerIn(BaseModel):
    result: Optional[Literal["ok", "not_ok"]] = None
    value: Optional[float] = Field(None, allow_inf_nan=False)
    choice: Optional[str] = Field(None, max_length=300)
    note: Optional[str] = Field(None, max_length=500)
    photo_ref: Optional[str] = Field(None, max_length=200, description="From POST /floor/photos")


class RoundRunIn(BaseModel):
    client_id: str = Field(min_length=8, max_length=80)
    section_id: UUID
    version: int = Field(ge=1)
    your_name: str = Field(min_length=1, max_length=120)
    started_at: datetime
    finished_at: datetime
    period_start: Optional[datetime] = None
    scanned: bool = False
    answers: dict[str, AnswerIn] = Field(max_length=200)


class RoundSyncIn(BaseModel):
    items: list[RoundRunIn] = Field(min_length=1, max_length=MAX_BATCH)


class RoundTicket(BaseModel):
    checkpoint_id: str
    label: str
    ticket_id: UUID
    number: int
    created: bool


class RoundRunResult(BaseModel):
    client_id: str
    status: Literal["saved", "duplicate", "rejected"]
    error: Optional[str] = None
    tickets: list[RoundTicket] = []


class RoundSyncOut(BaseModel):
    results: list[RoundRunResult]


class RoundTotals(BaseModel):
    done: int
    late: int
    skipped: int
    open: int
    on_time_pct: Optional[int] = None


class RoundHistory(BaseModel):
    start: datetime
    status: Literal["due", "overdue", "done", "late", "skipped"]
    finished_at: Optional[datetime] = None


class RoundCompliance(BaseModel):
    section_id: UUID
    title: str
    line_id: UUID
    line_name: str
    frequency: Literal["shift", "daily", "weekly"]
    team_name: str
    totals: RoundTotals
    history: list[RoundHistory]


class RoundTeamTotals(BaseModel):
    team_name: str
    totals: RoundTotals


class RoundTrendLink(BaseModel):
    ticket_id: Optional[UUID] = None
    ticket_number: Optional[int] = None
    project_id: Optional[UUID] = None
    project_title: Optional[str] = None


class RoundTrend(BaseModel):
    section_id: UUID
    checkpoint_id: str
    machine_id: Optional[UUID] = None
    machine_name: str
    label: str
    count: int
    last_answer: str
    last_at: datetime
    weeks: list[int]
    ticket_id: Optional[UUID] = None
    ticket_number: Optional[int] = None
    ticket_status: Optional[str] = None
    links: list[RoundTrendLink]


class RoundComplianceOut(BaseModel):
    days: int
    rounds: list[RoundCompliance]
    teams: list[RoundTeamTotals]
    trends: list[RoundTrend]


class RoundPhoto(BaseModel):
    data_url: str


class TrendLinkIn(BaseModel):
    section_id: UUID
    checkpoint_id: str = Field(min_length=1, max_length=40)
    machine_id: Optional[UUID] = None
    ticket_id: Optional[UUID] = None
    project_id: Optional[UUID] = None


def _repo():
    from store import rounds

    return rounds


def _docs():
    from jobqueue import get_documents

    return get_documents()


@router.get("/plants/{plant_id}/rounds", response_model=RoundsOut)
def list_rounds(plant_id: UUID, line_id: Optional[UUID] = None,
                area: Optional[str] = Query(None, max_length=64, description=AREA_DESCRIPTION), principal=READ) -> Any:
    with tenant_db(principal) as s:
        out = _repo().list_rounds(s, plant_id, line_id=line_id)
        scope = scope_of(s, line_id, area) if line_id else None
    if scope:
        out["rounds"] = [r for r in out["rounds"] if _covers(scope, r["machine_ids"])]
    return out


@router.put("/rounds/{section_id}/schedule", response_model=RoundSchedule)
def set_schedule(section_id: UUID, body: ScheduleIn, principal=WRITE) -> Any:
    with tenant_db(principal) as s:
        return _repo().set_schedule(s, section_id, frequency=body.frequency, team_id=body.team_id, tz=body.tz)


def _covers(scope: Any, machine_ids: list) -> bool:
    return any(scope.holds(m) for m in machine_ids) if machine_ids else scope.holds(None)


def _attach_photo(principal: Any, s: Any, finding: dict[str, Any], by: tuple[UUID, str]) -> None:
    """Copy a finding's photo onto its ticket. A photo that is gone never blocks the round or its ticket."""
    from store import tickets

    ref = finding["photo_ref"]
    m = PHOTO_REF_RE.fullmatch(ref or "")
    if not m:
        return
    upload_id = f"round-{finding['id']}"
    try:
        docs = _docs()
        data = docs.get(ref, str(principal.tenant_id))
        base = f"tickets/{principal.tenant_id}/{finding['ticket_id']}/{uuid4().hex}"
        key, preview_key, mime = f"{base}-round.{m.group(1)}", None, EXT_TYPE["." + m.group(1)]
        docs.put(key, str(principal.tenant_id), data)
        small = make_preview(data, mime)
        if small is not None:
            preview_key = f"{base}-preview.jpg"
            docs.put(preview_key, str(principal.tenant_id), small)
    except Exception:  # noqa: BLE001 - storage trouble: the finding and the ticket stay
        log.warning("round_photo_not_attached", extra={"event": "round_photo_not_attached"})
        return
    tickets.record_upload(s, finding["ticket_id"], by, name=f"round.{m.group(1)}", mime=mime, size_bytes=len(data),
                          storage_key=key, preview_key=preview_key, upload_id=upload_id)


@router.post("/rounds/sync", response_model=RoundSyncOut)
def sync_rounds(body: RoundSyncIn, principal=WRITE) -> RoundSyncOut:
    """Finished rounds from the phone's queue. Each item stands alone: one bad item never loses the others."""
    from store.errors import StoreError

    results = []
    for x in body.items:
        by = (UUID(str(principal.user_id)) if principal.user_id else None, x.your_name.strip() or "Operator")
        for a in x.answers.values():
            if a.photo_ref is not None and not PHOTO_REF_RE.fullmatch(a.photo_ref):
                raise HTTPException(422, "photo_ref must come from POST /floor/photos")
        utc = lambda d: d if d.tzinfo else d.replace(tzinfo=timezone.utc)  # noqa: E731
        try:
            with tenant_db(principal) as s:
                r = _repo().record_run(
                    s, section_id=x.section_id, version=x.version, client_id=x.client_id, started_at=utc(x.started_at),
                    finished_at=utc(x.finished_at), period_start=utc(x.period_start) if x.period_start else None,
                    scanned=x.scanned, answers={k: a.model_dump(exclude_none=True) for k, a in x.answers.items()}, by=by)
                for f in r["findings"]:
                    if f["photo_ref"]:
                        _attach_photo(principal, s, f, by)
        except StoreError as e:
            results.append(RoundRunResult(client_id=x.client_id, status="rejected", error=e.message))
            continue
        results.append(RoundRunResult(client_id=x.client_id, status=r["status"], tickets=[
            RoundTicket(checkpoint_id=f["checkpoint_id"], label=f["label"], ticket_id=f["ticket_id"], number=f["ticket_number"],
                        created=f["ticket_created"]) for f in r["findings"]]))
    log.info("rounds_synced", extra={"event": "rounds_synced", "count": len(results)})
    return RoundSyncOut(results=results)


@router.get("/plants/{plant_id}/rounds/compliance", response_model=RoundComplianceOut)
def compliance(plant_id: UUID, line_id: Optional[UUID] = None, days: int = Query(14, ge=1, le=90),
               area: Optional[str] = Query(None, max_length=64, description=AREA_DESCRIPTION), principal=READ) -> Any:
    with tenant_db(principal) as s:
        scope = scope_of(s, line_id, area) if line_id else None
        rounds = None
        if scope:      # a round belongs to an area when one of its checkpoints is there
            rounds = {r["section_id"]: r["machine_ids"] for r in _repo().list_rounds(s, plant_id, line_id=line_id)["rounds"]}
            rounds = {k for k, ids in rounds.items() if _covers(scope, ids)}
        only = {"only_rounds": rounds, "holds": scope.holds} if scope else {}
        return _repo().compliance(s, plant_id, line_id=line_id, days=days, **only)


@router.post("/rounds/trends/link", status_code=204)
def link_trend(body: TrendLinkIn, principal=WRITE) -> Response:
    with tenant_db(principal) as s:
        _repo().link_trend(s, section_id=body.section_id, checkpoint_id=body.checkpoint_id, machine_id=body.machine_id,
                           ticket_id=body.ticket_id, project_id=body.project_id,
                           by=(UUID(str(principal.user_id)), ""))
    return Response(status_code=204)


@router.get("/rounds/photos/{ref}", response_model=RoundPhoto)
def photo(ref: str = Path(max_length=80), principal=READ) -> RoundPhoto:
    """A small preview as a data URL: the phone keeps it, so what good looks like shows with no signal."""
    m = PHOTO_REF_RE.fullmatch(ref)
    if not m:
        raise HTTPException(404, "Photo not found")
    try:
        data = _docs().get(ref, str(principal.tenant_id))       # keyed by tenant: another tenant's ref finds nothing
    except Exception:  # noqa: BLE001
        raise HTTPException(404, "Photo not found") from None
    mime = EXT_TYPE["." + m.group(1)]
    small = make_preview(data, mime)
    if small is not None:
        data, mime = small, "image/jpeg"
    return RoundPhoto(data_url=f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}")
