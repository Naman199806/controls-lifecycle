"""Maintenance by usage (brief 217): meters per machine, PM plans by usage or calendar, forecast.

GET  /usage-plans                                  active plans with progress and forecast (?plant_id, ?machine_id)
POST /machines/{id}/usage-plans                    every N run hours / cycles / parts / days, whichever comes first
POST /usage-plans/{id}/retire                      stop a plan
POST /usage-plans/{id}/ticket                      a person makes the suggested PM ticket (meter says "check this")
GET  /usage-plans/{id}/history                     each time it was done: what was used, what the meters read
GET  /machines/{id}/usage-meters                   run hours, cycles, parts: today, 14-day rate, trust, hand readings
POST /machines/{id}/usage-meters/{kind}/readings   a hand reading where no signal exists (who and when kept)
GET  /plants/{id}/usage-settings                   the plant's warning percent (default 90)
PUT  /plants/{id}/usage-settings

Fixed rules (``rules.usage_meters``); the worker job ``refresh_usage_pm`` reads the signals and opens one PM ticket per
due plan. Read-only toward PLCs, MES and the CMMS.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from rules import usage_meters as um

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["usage-pm"])

Kind = Literal["run_hours", "cycles", "parts"]
State = Literal["ok", "warning", "due"]
HISTORY_DAYS = 3650


def _now() -> datetime:   # patched in tests
    return datetime.now(timezone.utc)


def _store():
    from store import usage_meters
    return usage_meters


class CriterionOut(BaseModel):
    kind: Literal["run_hours", "cycles", "parts", "days"]
    every: float
    used: float
    remaining: float
    pct: int
    state: State
    days_left: Optional[int]


class UsagePlanOut(BaseModel):
    id: UUID
    machine_id: UUID
    machine_name: str
    line_id: UUID
    title: str
    last_done: date
    state: State
    criteria: list[CriterionOut]
    days_left: Optional[int] = Field(description="Days until due at the last 14 days' rate; null when not forecast")
    forecast: str
    check_this: list[str] = Field(description="Why a meter this plan uses should be checked (brief 214)")
    suggest_ticket: bool = Field(description="Due only on a flagged meter: not created by itself, a person decides")
    ticket_id: Optional[UUID]
    ticket_number: Optional[int]


class UsagePlanList(BaseModel):
    items: list[UsagePlanOut]
    next_cursor: Optional[str] = None


class UsagePlanIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    every_run_hours: Optional[int] = Field(default=None, ge=1, le=1_000_000)
    every_cycles: Optional[int] = Field(default=None, ge=1, le=1_000_000_000)
    every_parts: Optional[int] = Field(default=None, ge=1, le=1_000_000_000)
    every_days: Optional[int] = Field(default=None, ge=1, le=3650)
    last_done: Optional[date] = Field(default=None, description="Count from this day (default today)")
    parts_per_cycle: Optional[int] = Field(default=None, ge=1, le=100_000, description="For the cycles meter")
    your_name: str = Field(min_length=1, max_length=120)


class UsageNameIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)


class ReadingIn(BaseModel):
    reading: float = Field(ge=0, le=1e12, description="The number on the meter")
    day: Optional[date] = None
    reset: bool = Field(default=False, description="The meter was zeroed or replaced")
    your_name: str = Field(min_length=1, max_length=120)


class ReadingOut(BaseModel):
    day: date
    reading: float
    by_name: str
    recorded_at: datetime


class MeterOut(BaseModel):
    kind: Kind
    source: Literal["signal", "manual"]
    today: float
    last_14_days: float
    per_day: Optional[float]
    total: float = Field(description="Everything counted since the meter started")
    check_reason: Optional[str]
    readings: list[ReadingOut]


class MachineMetersOut(BaseModel):
    machine_id: UUID
    meters: list[MeterOut]


class ServiceOut(BaseModel):
    ticket_id: UUID
    done_on: date
    outcome: str
    used: dict[str, float]
    meters: dict[str, float]
    by_name: str
    at: datetime


class UsageSettings(BaseModel):
    warn_pct: int = Field(ge=1, le=100)


def _plans_out(s: Any, plans: list[Any]) -> list[UsagePlanOut]:
    """Store plans -> progress and forecast, with one usage read for all of them."""
    st = _store()
    today = _now().date()
    if not plans:
        return []
    meters = st.meters(s, sorted({p.machine_id for p in plans}, key=str))
    since = min(min(p.base_on for p in plans), today - timedelta(days=um.RATE_DAYS))
    used = st.usage(s, [m.id for m in meters], since)
    spans = st.meter_spans(s, [m.id for m in meters])
    warn: dict[UUID, int] = {}
    out = []
    for p in plans:
        mine = {m.kind: m for m in meters if m.machine_id == p.machine_id}
        by_kind = {k: used.get(m.id, {}) for k, m in mine.items()}
        rates = {k: um.daily_rate(by_kind[k], today=today, first_day=spans[m.id][0] if m.id in spans else None)
                 for k, m in mine.items()}
        if p.plant_id not in warn:
            warn[p.plant_id] = st.warn_pct(s, p.plant_id)
        status = um.evaluate(um.plan_criteria(p, by_kind, today), warn_pct=warn[p.plant_id], rates=rates)
        kinds = [c.kind for c in status.criteria]
        flagged = [k for k in kinds if k in mine and mine[k].check_reason]
        open_ticket = p.ticket_id is not None and p.ticket_status not in ("done", "verified")
        out.append(UsagePlanOut(
            id=p.id, machine_id=p.machine_id, machine_name=p.machine_name, line_id=p.line_id, title=p.title,
            last_done=p.base_on, state=status.state, criteria=[CriterionOut(**vars(c)) for c in status.criteria],
            days_left=status.days_left, forecast=status.text,
            check_this=[f"{um.UNITS[k]}: {mine[k].check_reason}" for k in flagged],
            suggest_ticket=status.state == "due" and not open_ticket and not um.may_auto_create(status, flagged),
            ticket_id=p.ticket_id if open_ticket else None,
            ticket_number=p.ticket_number if open_ticket else None))
    return out


def _list(principal: Any, plant_id: Optional[UUID], machine_id: Optional[UUID], cursor: Optional[str],
          limit: int) -> UsagePlanList:
    with tenant_db(principal) as s:
        page = _store().list_plans(s, plant_id=plant_id, machine_id=machine_id, cursor=cursor, limit=limit)
        return UsagePlanList(items=_plans_out(s, page.items), next_cursor=page.next_cursor)


@router.get("/usage-plans", response_model=UsagePlanList)
async def list_usage_plans(plant_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
                           cursor: Optional[str] = None, limit: int = Query(default=100, ge=1, le=200),
                           principal=Depends(require("plant:read"))) -> UsagePlanList:
    return await run_in_threadpool(_list, principal, plant_id, machine_id, cursor, limit)


def _by(principal: Any, name: str) -> tuple[UUID, str]:
    return UUID(str(principal.user_id)), name.strip()


def _create(principal: Any, machine_id: UUID, body: UsagePlanIn) -> UsagePlanOut:
    st = _store()
    today = _now().date()
    last_done = min(body.last_done or today, today)
    every = {"run_hours": body.every_run_hours, "cycles": body.every_cycles, "parts": body.every_parts,
             "days": body.every_days}
    with tenant_db(principal) as s:
        st.machine(s, machine_id)
        offsets: dict[str, float] = {}
        for kind in st.KINDS:
            if not every[kind]:
                continue
            meter = st.ensure_meter(s, machine_id, kind, body.parts_per_cycle if kind == "cycles" else None)
            if last_done == today:       # "done today": what was already used today does not count
                offsets[kind] = st.usage(s, [meter.id], today)[meter.id].get(today, 0.0)
        plan = st.create_plan(s, machine_id, title=body.title, every=every, last_done=last_done, offsets=offsets,
                              by=_by(principal, body.your_name))
        return _plans_out(s, [plan])[0]


@router.post("/machines/{machine_id}/usage-plans", response_model=UsagePlanOut, status_code=201)
async def create_usage_plan(machine_id: UUID, body: UsagePlanIn,
                            principal=Depends(require("plant:write"))) -> UsagePlanOut:
    return await run_in_threadpool(_create, principal, machine_id, body)


def _retire(principal: Any, plan_id: UUID) -> UsagePlanOut:
    with tenant_db(principal) as s:
        return _plans_out(s, [_store().retire_plan(s, plan_id)])[0]


@router.post("/usage-plans/{plan_id}/retire", response_model=UsagePlanOut)
async def retire_usage_plan(plan_id: UUID, principal=Depends(require("plant:write"))) -> UsagePlanOut:
    return await run_in_threadpool(_retire, principal, plan_id)


def _ticket(principal: Any, plan_id: UUID, name: str) -> UsagePlanOut:
    st = _store()
    with tenant_db(principal) as s:
        out = _plans_out(s, [st.get_plan(s, plan_id)])[0]
        st.open_ticket(s, plan_id, by=_by(principal, name),
                       why=f"PM for usage plan \"{out.title}\": {out.forecast}. Made by a person.")
        return _plans_out(s, [st.get_plan(s, plan_id)])[0]


@router.post("/usage-plans/{plan_id}/ticket", response_model=UsagePlanOut)
async def create_usage_ticket(plan_id: UUID, body: UsageNameIn,
                              principal=Depends(require("plant:write"))) -> UsagePlanOut:
    return await run_in_threadpool(_ticket, principal, plan_id, body.your_name)


def _history(principal: Any, plan_id: UUID) -> list[ServiceOut]:
    st = _store()
    with tenant_db(principal) as s:
        st.get_plan(s, plan_id)
        return [ServiceOut(ticket_id=r.ticket_id, done_on=r.done_on, outcome=r.outcome, used=r.used, meters=r.meters,
                           by_name=r.by_name, at=r.at) for r in st.services(s, plan_id, 20)]


@router.get("/usage-plans/{plan_id}/history", response_model=list[ServiceOut])
async def usage_plan_history(plan_id: UUID, principal=Depends(require("plant:read"))) -> list[ServiceOut]:
    return await run_in_threadpool(_history, principal, plan_id)


def _meters(principal: Any, machine_id: UUID) -> MachineMetersOut:
    st = _store()
    today = _now().date()
    with tenant_db(principal) as s:
        st.machine(s, machine_id)
        sigs = st.signals(s, machine_id)
        have = {m.kind: m for m in st.meters(s, [machine_id])}
        ids = [m.id for m in have.values()]
        used = st.usage(s, ids, today - timedelta(days=um.RATE_DAYS))
        spans = st.meter_spans(s, ids)
        out = []
        for kind in st.KINDS:
            m = have.get(kind)
            days = used.get(m.id, {}) if m else {}
            span = spans.get(m.id) if m else None
            rate = um.daily_rate(days, today=today, first_day=span[0] if span else None)
            manual = not st.has_signal(sigs, kind)
            out.append(MeterOut(
                kind=kind, source="manual" if manual else "signal", today=round(days.get(today, 0.0), 2),
                last_14_days=round(sum(n for d, n in days.items() if d < today), 2),
                per_day=None if rate is None else round(rate, 2), total=round(span[1], 2) if span else 0.0,
                check_reason=m.check_reason if m else None,
                readings=[ReadingOut(day=r.day, reading=r.reading, by_name=r.by_name or "", recorded_at=r.recorded_at)
                          for r in st.manual_readings(s, m.id)] if m else []))
        return MachineMetersOut(machine_id=machine_id, meters=out)


@router.get("/machines/{machine_id}/usage-meters", response_model=MachineMetersOut)
async def machine_usage_meters(machine_id: UUID, principal=Depends(require("plant:read"))) -> MachineMetersOut:
    return await run_in_threadpool(_meters, principal, machine_id)


def _reading(principal: Any, machine_id: UUID, kind: str, body: ReadingIn) -> MachineMetersOut:
    from store.errors import StoreInvalidInput, StoreInvalidTransition

    st = _store()
    today = _now().date()
    day = body.day or today
    if day > today:
        raise StoreInvalidInput("a reading cannot be for a future day", details={"field": "day"})
    with tenant_db(principal) as s:
        st.machine(s, machine_id)
        if st.has_signal(st.signals(s, machine_id), kind):
            raise StoreInvalidTransition("this meter is read from a mapped signal; hand readings are not needed")
        meter = st.ensure_meter(s, machine_id, kind)
        last = st.last_manual(s, meter.id)
        try:
            spread = um.spread_manual(last[0] if last else None, last[1] if last else None, day, body.reading,
                                      reset=body.reset)
        except ValueError as exc:
            raise StoreInvalidInput(str(exc), details={"field": "reading"}) from exc
        st.add_manual(s, meter.id, day, body.reading, spread, _by(principal, body.your_name))
    return _meters(principal, machine_id)


@router.post("/machines/{machine_id}/usage-meters/{kind}/readings", response_model=MachineMetersOut)
async def add_usage_reading(machine_id: UUID, kind: Kind, body: ReadingIn,
                            principal=Depends(require("plant:write"))) -> MachineMetersOut:
    return await run_in_threadpool(_reading, principal, machine_id, kind, body)


def _settings(principal: Any, plant_id: UUID, pct: Optional[int]) -> UsageSettings:
    st = _store()
    with tenant_db(principal) as s:
        return UsageSettings(warn_pct=st.warn_pct(s, plant_id) if pct is None else st.set_warn_pct(s, plant_id, pct))


@router.get("/plants/{plant_id}/usage-settings", response_model=UsageSettings)
async def get_usage_settings(plant_id: UUID, principal=Depends(require("plant:read"))) -> UsageSettings:
    return await run_in_threadpool(_settings, principal, plant_id, None)


@router.put("/plants/{plant_id}/usage-settings", response_model=UsageSettings)
async def put_usage_settings(plant_id: UUID, body: UsageSettings,
                             principal=Depends(require("plant:write"))) -> UsageSettings:
    return await run_in_threadpool(_settings, principal, plant_id, body.warn_pct)


__all__ = ["router"]
