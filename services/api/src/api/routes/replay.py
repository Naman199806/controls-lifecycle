"""A past shift on the line map (brief 313): the stored stops, records and buffer levels of one shift. Read only.

GET /lines/{line_id}/replay?start=   the shift containing `start` (default: the newest shift with history), and the
                                     shifts of the 28 days before it, newest first.

Shift times come from the line's calendar (rules.shift, brief 289). The web works out what each machine was doing at a
moment and the overlays from this (apps/web/features/map-overlays), so the 2D and 3D views agree.

GET /lines/{line_id}/motion?start=&end=  (brief 341) what the 3D view's belts and buffers move by: each machine's parts
                                     per minute from its mapped good counter (rules.motion) and its buffer levels.
                                     Without a window: the last 15 minutes.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require
from .shifts import _load_calendar, _rules_calendar

router = APIRouter(tags=["live"])

HISTORY = timedelta(days=28)
MAX_MACHINES = 100
BASIS = ("Stored history only. Stopped or faulted: a stored stop. Running: no stored stop while the machine has a record "
         "(its tag readings, or else a production run); idle time is not stored. Otherwise no data.")


def _now() -> datetime:   # patched in tests
    return datetime.now(timezone.utc)


class ReplayShift(BaseModel):
    name: str
    day: date
    start: datetime
    end: datetime


class ReplayStop(BaseModel):
    state: Literal["stopped", "faulted"]
    started_at: datetime
    ended_at: Optional[datetime]
    reason_code: Optional[str]
    reason_text: Optional[str]
    planned: bool


class ReplayPoint(BaseModel):
    ts: datetime
    value: float


class ReplayBuffer(BaseModel):
    name: str
    unit: Optional[str]
    points: list[ReplayPoint] = Field(description="Minute averages, oldest first")


class ReplayMachine(BaseModel):
    id: UUID
    name: str
    stops: list[ReplayStop]
    seen: list[tuple[datetime, datetime]] = Field(description="When the machine has a record in the shift")
    buffers: list[ReplayBuffer]


class ReplayOut(BaseModel):
    line_id: UUID
    tz: str
    as_of: datetime
    shifts: list[ReplayShift] = Field(description="Shifts of the last 28 days of history, newest first")
    shift: Optional[ReplayShift]
    machines: list[ReplayMachine]
    unassigned_stops: int = Field(description="Stops of the shift that name no machine, so the map cannot show them")
    basis: str = BASIS


def _aware(raw: str, name: str = "start") -> datetime:
    try:
        v = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, f"{name} must be an ISO 8601 date-time") from None
    return v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v.astimezone(timezone.utc)


@router.get("/lines/{line_id}/replay", response_model=ReplayOut)
def line_replay(line_id: UUID,
                start: Optional[str] = Query(default=None, description="Any moment of the wanted shift (ISO 8601)"),
                principal=Depends(require("plant:read"))) -> ReplayOut:
    import store
    from rules import shift as rs
    from store import replay as repo

    now = _now()
    wanted = _aware(start) if start else None
    with tenant_db(principal) as s:
        store.lines.get(s, line_id)                       # 404 for another tenant's line
        machines = list(store.machines.list(s, line_id=line_id, limit=MAX_MACHINES).items)
        ids = [m.id for m in machines]
        cal = _load_calendar(s, line_id)
        rc = _rules_calendar(cal)
        latest = repo.latest_record(s, line_id, ids)
        anchor = min(latest, now) if latest else now
        windows = [w for w in rs.shift_windows(rc, anchor - HISTORY, anchor + timedelta(seconds=1))
                   if w.start <= anchor][::-1]
        if wanted is None:
            window = windows[0] if windows else None
        else:
            window = rs.shift_at(rc, wanted)
            if window is None or window.start > now:
                raise HTTPException(422, "no shift of this line's calendar has started at that moment")
        stops, seen, buffers, unassigned = [], {}, [], 0
        if window is not None:
            end = min(window.end, now)
            stops = repo.stops(s, ids, window.start, end)
            seen = repo.seen(s, line_id, ids, window.start, end, now=now)
            buffers = repo.buffers(s, ids, window.start, end)
            unassigned = repo.unassigned_stops(s, line_id, window.start, end)

    def out(w) -> ReplayShift:
        return ReplayShift(name=w.name, day=w.day, start=w.start, end=w.end)

    return ReplayOut(
        line_id=line_id, tz=cal.tz, as_of=now, shifts=[out(w) for w in windows],
        shift=out(window) if window else None, unassigned_stops=unassigned,
        machines=[ReplayMachine(
            id=m.id, name=m.name,
            stops=[ReplayStop(state="faulted" if x.state == "faulted" else "stopped", started_at=x.started_at,
                              ended_at=x.ended_at, reason_code=x.reason_code, reason_text=x.reason_text,
                              planned=x.planned) for x in stops if x.machine_id == m.id],
            seen=seen.get(m.id, []),
            buffers=[ReplayBuffer(name=b.name, unit=b.unit, points=[ReplayPoint(ts=t, value=v) for t, v in b.points])
                     for b in buffers if b.machine_id == m.id]) for m in machines])


# ---- motion (brief 341) ----------------------------------------------------------------------------

LIVE_WINDOW = timedelta(minutes=15)
MAX_WINDOW = timedelta(hours=24)
LEVEL_FRESH = timedelta(minutes=10)
SILENT = ("quiet", "down", "waiting")      # collector states in which nothing new is arriving (brief 333)


class RateStepOut(BaseModel):
    start: datetime
    end: datetime
    per_min: Optional[float] = Field(description="Good parts a minute; null where it could not be measured")


class MotionMachine(BaseModel):
    id: UUID
    name: str
    counter: bool = Field(description="A good counter is mapped on a connection that is on")
    last_count_at: Optional[datetime]
    silent: Optional[Literal["quiet", "down", "waiting"]] = Field(
        description="The collector delivers nothing new (live only)")
    silent_since: Optional[datetime]
    running: Optional[bool] = Field(description="By the newest mapped run-state reading (live only)")
    old_after_seconds: int = Field(description="A count older than this is old (rules.motion.old_after)")
    steps: list[RateStepOut]
    levels: list[ReplayBuffer]


class MotionOut(BaseModel):
    line_id: UUID
    as_of: datetime
    start: datetime
    end: datetime
    level_fresh_seconds: int
    machines: list[MotionMachine]


@router.get("/lines/{line_id}/motion", response_model=MotionOut)
def line_motion(line_id: UUID,
                start: Optional[str] = Query(default=None, description="Start of the window (ISO 8601)"),
                end: Optional[str] = Query(default=None, description="End of the window (ISO 8601)"),
                principal=Depends(require("plant:read"))) -> MotionOut:
    import store
    from rules import motion as rules
    from store import motion as repo
    from store import replay as history

    now = _now()
    live = start is None and end is None
    until = min(_aware(end, "end"), now) if end else now
    since = _aware(start) if start else until - LIVE_WINDOW
    if not timedelta(0) < until - since <= MAX_WINDOW:
        raise HTTPException(422, "the window must be longer than nothing and at most 24 hours")
    with tenant_db(principal) as s:
        store.lines.get(s, line_id)                       # 404 for another tenant's line
        machines = list(store.machines.list(s, line_id=line_id, limit=MAX_MACHINES).items)
        counters: dict = {}
        for c in repo.counters(s, line_id):
            counters.setdefault(c.machine_id, c)          # the connection that delivered last
        gaps = store.connections.line_gaps(s, line_id, since, until) if counters else []
        read = {m: repo.readings(s, c.connection_id, c.address, since, until) for m, c in counters.items()}
        steps = {m: rules.rate_steps(read[m], [(g.start, g.end) for g in gaps if g.connection_id == c.connection_id])
                 for m, c in counters.items()}
        buffers = history.buffers(s, [m.id for m in machines], since, until)

    def machine(m) -> MotionMachine:
        c = counters.get(m.id)
        state = c.health.get("collector") if c and live else None
        silent = state if state in SILENT else None
        return MotionMachine(
            id=m.id, name=m.name, counter=c is not None, last_count_at=c.last_seen if c else None, silent=silent,
            silent_since=(c.health.get("quiet_since") or c.health.get("reported_at")) if silent else None,
            running=rules.running(c.run_value, c.run_params) if c and live else None,
            old_after_seconds=int(rules.old_after(read.get(m.id, [])).total_seconds()),
            steps=[RateStepOut(start=x.start, end=x.end, per_min=x.per_min) for x in steps.get(m.id, [])],
            levels=[ReplayBuffer(name=b.name, unit=b.unit, points=[ReplayPoint(ts=t, value=v) for t, v in b.points])
                    for b in buffers if b.machine_id == m.id])

    return MotionOut(line_id=line_id, as_of=now, start=since, end=until,
                     level_fresh_seconds=int(LEVEL_FRESH.total_seconds()), machines=[machine(m) for m in machines])


__all__ = ["router"]
