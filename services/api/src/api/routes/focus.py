"""Pilot focus (brief 141): one line, one problem, five things on screen.

GET    /focus                     the tenant's setting (on by default while in a pilot), the pilot line, who may change it
PUT    /focus                     owner/admin: {enabled}: turn the short sidebar on or off for everyone in the company
DELETE /focus                     owner/admin: back to the default (on while the company has a pilot)
GET    /focus/home?line_id=       Home in focus mode: the one number (downtime minutes this week against the baseline
                                  week, MTTR, repeat stops), the line's open stops, and what to fix first

Focus changes the menu, never access: every page still opens by URL. Every number comes from existing deterministic
code: ``rules.line_health`` (what a stop is; downtime and MTTR as the pilot report defines them) and
``rules.repeat_faults.group_orders`` (same fault on the same machine). When brief 140's ``rules.impact`` lands these
switch to it (see PR notes). Reads only: nothing is written to a PLC, MES or CMMS, and no LLM is called.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules import line_health as lh
from rules import repeat_faults as rf
from store import cockpit as cockpit_store
from store import focus as focus_store
from store import pilot as pilot_store
from store._sql import one_or_none

from ..area_scope import AREA_DESCRIPTION, scope_of
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["focus"])

WEEK_DAYS = 7
BASELINE_DAYS = 30
REPEAT_DAYS = 14
FIX_FIRST_DAYS = 30
MAX_FIX_FIRST = 5
MIN_COMPARE_STOPS = 10
METHOD = (
    "A stop is a corrective work order (or one with a failure code) on a machine of this line, from the plant's CMMS. "
    "Downtime minutes: the sum of the stops' recorded downtime. MTTR: mean minutes from a stop's work order opening to "
    "closing (closed stops only). Repeat stop: a stop with the same fault on the same machine as one in the "
    f"{REPEAT_DAYS} days before it (rules.repeat_faults). This week is the last {WEEK_DAYS} days; the baseline week "
    f"is the {BASELINE_DAYS} days before the pilot started (or before this week when there is no pilot), scaled to "
    f"{WEEK_DAYS} days. MTTR is an average, so it is not scaled.")
FIX_FIRST_RULE = (
    f"Faults on this line in the last {FIX_FIRST_DAYS} days, grouped as the same fault on the same machine "
    "(rules.repeat_faults), ranked by downtime minutes, then by number of stops.")
WHY_FIVE = (
    "Pilot focus keeps the menu to the one problem the pilot is measured on: stops on this line get fixed faster and "
    "come back less. Home shows the number, Stops is where a tech works a stop, Line main holds what the line knows, "
    "Results is the pilot against its baseline, Review is what waits for a person. Everything else is under More and "
    "every page still opens by its link. An owner or admin can turn focus off here for the whole company.")

Key = Literal["downtime_minutes", "mttr_minutes", "repeat_stops"]
Source = Literal["admin", "pilot", "default"]


# ---- schemas --------------------------------------------------------------------------------

class FocusSettingOut(BaseModel):
    enabled: bool
    source: Source = Field(description="admin: an owner/admin chose; pilot: on because the company has a pilot; "
                                       "default: off, no pilot")
    pilot_line_id: Optional[UUID]
    pilot_line_name: Optional[str]
    updated_by: Optional[UUID]
    updated_at: Optional[datetime]
    can_edit: bool
    why: str = WHY_FIVE


class FocusSettingIn(BaseModel):
    enabled: bool


class FocusWindowOut(BaseModel):
    since: date
    until: date
    days: int
    label: str
    stops: int


class FocusNumberOut(BaseModel):
    key: Key
    label: str
    unit: str
    this_week: Optional[float]
    baseline_week: Optional[float]
    change: Optional[float] = Field(description="this_week - baseline_week; lower is better for all three")
    better: Optional[bool]


class FocusOpenStopOut(BaseModel):
    id: UUID
    title: str
    severity: int
    status: str
    started_at: datetime
    machine_id: Optional[UUID]
    machine: Optional[str]
    fault_code: Optional[str]


class FocusFixFirstOut(BaseModel):
    machine_id: Optional[UUID]
    machine: str
    fault: str
    basis: str
    stops: int
    downtime_minutes: int
    last_stop: date
    evidence: list[str]


class FocusHomeOut(BaseModel):
    line_id: UUID
    line_name: str
    as_of: date
    week: FocusWindowOut
    baseline: FocusWindowOut
    numbers: list[FocusNumberOut]
    open_stops: list[FocusOpenStopOut]
    fix_first: list[FocusFixFirstOut]
    notes: list[str]
    method: str = METHOD
    fix_first_rule: str = FIX_FIRST_RULE
    area_name: Optional[str] = Field(default=None, description="Set when the numbers are of one area only")
    open_stops_elsewhere: int = Field(default=0, description="Open stops outside that area: never silently hidden")


# ---- the numbers (pure) ---------------------------------------------------------------------

@dataclass(frozen=True)
class Window:
    since: date
    until: date
    label: str

    @property
    def days(self) -> int:
        return (self.until - self.since).days + 1


def _day(d: datetime) -> date:
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).date()


def windows(today: date, pilot_start: Optional[date]) -> tuple[Window, Window]:
    """This week (the last 7 days, today included) and the baseline (the 30 days before the pilot, or this week)."""
    week = Window(today - timedelta(days=WEEK_DAYS - 1), today, "Last 7 days")
    if pilot_start is not None and pilot_start <= today:
        end = pilot_start - timedelta(days=1)
        label = f"{BASELINE_DAYS} days before the pilot started on {pilot_start.isoformat()}"
    else:
        end = week.since - timedelta(days=1)
        label = f"{BASELINE_DAYS} days before this week (no pilot started yet)"
    return week, Window(end - timedelta(days=BASELINE_DAYS - 1), end, label)


def stops_in(orders: Sequence[lh.WorkOrderIn], w: Window) -> list[lh.WorkOrderIn]:
    return [o for o in orders if o.is_failure and w.since <= _day(o.opened_at) <= w.until]


def repeat_stops(orders: Sequence[lh.WorkOrderIn], w: Window) -> int:
    """Stops in the window with the same fault on the same machine as a stop in the 14 days before them."""
    lookback = Window(w.since - timedelta(days=REPEAT_DAYS), w.until, "")
    fails = stops_in(orders, lookback)
    by_id = {str(o.id): o for o in fails}
    n = 0
    for g in rf.group_orders(fails):
        members = sorted((by_id[i] for i in g.order_ids), key=lambda o: (o.opened_at, str(o.id)))
        for prev, cur in zip(members, members[1:]):
            if w.since <= _day(cur.opened_at) <= w.until and cur.opened_at - prev.opened_at <= timedelta(days=REPEAT_DAYS):
                n += 1
    return n


def _round(v: Optional[float], places: int = 1) -> Optional[float]:
    return None if v is None else round(v + 0.0, places)


def _number(key: Key, label: str, unit: str, now: Optional[float], base: Optional[float]) -> FocusNumberOut:
    change = None if now is None or base is None else _round(now - base)
    return FocusNumberOut(key=key, label=label, unit=unit, this_week=_round(now), baseline_week=_round(base),
                          change=change, better=None if change is None or change == 0 else change < 0)


def downtime_minutes(orders: Sequence[lh.WorkOrderIn], w: Window) -> float:
    return float(sum(o.downtime_minutes or 0 for o in stops_in(orders, w)))


def mttr_minutes(orders: Sequence[lh.WorkOrderIn], w: Window) -> Optional[float]:
    """Mean minutes opened -> closed over closed stops (rules.line_health.compute_kpis, in minutes, unrounded)."""
    fixes = [(o.closed_at - o.opened_at).total_seconds() / 60.0 for o in stops_in(orders, w)
             if o.closed_at is not None and o.closed_at >= o.opened_at]
    return sum(fixes) / len(fixes) if fixes else None


def numbers(orders: Sequence[lh.WorkOrderIn], week: Window, base: Window) -> list[FocusNumberOut]:
    scale = WEEK_DAYS / base.days
    return [
        _number("downtime_minutes", "Downtime this week", "minutes", downtime_minutes(orders, week),
                downtime_minutes(orders, base) * scale),
        _number("mttr_minutes", "Mean time to repair", "minutes", mttr_minutes(orders, week), mttr_minutes(orders, base)),
        _number("repeat_stops", "Repeat stops", "stops", float(repeat_stops(orders, week)),
                repeat_stops(orders, base) * scale),
    ]


def fix_first(orders: Sequence[lh.WorkOrderIn], today: date) -> list[FocusFixFirstOut]:
    w = Window(today - timedelta(days=FIX_FIRST_DAYS - 1), today, "")
    fails = stops_in(orders, w)
    by_id = {str(o.id): o for o in fails}
    out = []
    for g in rf.group_orders(fails):
        ms = [by_id[i] for i in g.order_ids]
        out.append(FocusFixFirstOut(
            machine_id=UUID(g.machine_id) if g.machine_id else None, machine=g.machine, fault=g.label, basis=g.basis,
            stops=len(ms), downtime_minutes=sum(o.downtime_minutes or 0 for o in ms),
            last_stop=max(_day(o.opened_at) for o in ms), evidence=[f"work_order:{o.id}" for o in ms]))
    out.sort(key=lambda f: (-f.downtime_minutes, -f.stops, f.machine, f.fault))
    return out[:MAX_FIX_FIRST]


def notes(orders: Sequence[lh.WorkOrderIn], week: Window, base: Window) -> list[str]:
    got = []
    n_base = len(stops_in(orders, base))
    if n_base == 0:
        got.append("No stops in the baseline window: import the CMMS work orders from before the pilot to compare.")
    elif n_base < MIN_COMPARE_STOPS:
        got.append(f"Only {n_base} stops in the baseline window: compare with care (fewer than {MIN_COMPARE_STOPS}).")
    return got


# ---- helpers --------------------------------------------------------------------------------

def get_focus_today() -> date:
    """Overridable in tests."""
    return datetime.now(timezone.utc).date()


def _is_admin(s: Any) -> bool:
    r = one_or_none(s, "select :t in (select my_admin_tenant_ids()) as ok", t=s.tenant_id)
    return bool(r and r.ok)


def _require_admin(s: Any) -> None:
    if not _is_admin(s):
        raise HTTPException(403, "Only an owner or admin can change pilot focus")


def _setting_out(st: focus_store.FocusSetting, can_edit: bool) -> FocusSettingOut:
    return FocusSettingOut(enabled=st.enabled, source=st.source, pilot_line_id=st.pilot_line_id,
                           pilot_line_name=st.pilot_line_name, updated_by=st.updated_by, updated_at=st.updated_at,
                           can_edit=can_edit)


def _orders(s: Any, line_id: UUID, since: date, until: date) -> list[lh.WorkOrderIn]:
    got = pilot_store.line_work_orders(s, line_id, since=datetime.combine(since, time.min, timezone.utc),
                                       until=datetime.combine(until, time.max, timezone.utc))
    return [lh.WorkOrderIn(id=str(o.id), machine_id=str(o.machine_id) if o.machine_id else None, machine=o.machine,
                           opened_at=o.opened_at, closed_at=o.closed_at, failure_code=o.failure_code,
                           description=o.description, downtime_minutes=o.downtime_minutes, type=o.type)
            for o in got]


# ---- routes ---------------------------------------------------------------------------------

@router.get("/focus", response_model=FocusSettingOut)
def get_focus(principal=Depends(require("plant:read"))) -> FocusSettingOut:
    with tenant_db(principal) as s:
        return _setting_out(focus_store.get_setting(s), _is_admin(s))


@router.put("/focus", response_model=FocusSettingOut)
def put_focus(body: FocusSettingIn, principal=Depends(require("plant:read"))) -> FocusSettingOut:
    with tenant_db(principal) as s:
        _require_admin(s)
        return _setting_out(focus_store.set_enabled(s, body.enabled), True)


@router.delete("/focus", response_model=FocusSettingOut)
def delete_focus(principal=Depends(require("plant:read"))) -> FocusSettingOut:
    with tenant_db(principal) as s:
        _require_admin(s)
        return _setting_out(focus_store.clear(s), True)


@router.get("/focus/home", response_model=FocusHomeOut)
def focus_home(line_id: Optional[UUID] = Query(default=None, description="Default: the pilot line"),
               area: Optional[str] = Query(default=None, max_length=64, description=AREA_DESCRIPTION),
               principal=Depends(require("plant:read")), today: date = Depends(get_focus_today)) -> FocusHomeOut:
    with tenant_db(principal) as s:
        if line_id is None:
            line_id = focus_store.get_setting(s).pilot_line_id
            if line_id is None:
                raise HTTPException(422, "No pilot line yet: pass line_id, or start a pilot in Settings > Plan")
        line = one_or_none(s, "select name from line where id = :l", l=line_id)
        if line is None:
            raise HTTPException(404, "Line not found")
        week, base = windows(today, focus_store.pilot_start(s, line_id))
        earliest = min(base.since, week.since, today - timedelta(days=FIX_FIRST_DAYS)) - timedelta(days=REPEAT_DAYS)
        orders = _orders(s, line_id, earliest, today)
        open_stops = cockpit_store.open_incidents(s, line_id)
        scope = scope_of(s, line_id, area)
    elsewhere = 0
    if scope:
        orders = [o for o in orders if scope.holds(o.machine_id)]
        here = [i for i in open_stops if scope.holds(i.machine_id)]
        elsewhere, open_stops = len(open_stops) - len(here), here
    return FocusHomeOut(
        area_name=scope.name if scope else None, open_stops_elsewhere=elsewhere,
        line_id=line_id, line_name=line.name, as_of=today,
        week=FocusWindowOut(since=week.since, until=week.until, days=week.days, label=week.label,
                            stops=len(stops_in(orders, week))),
        baseline=FocusWindowOut(since=base.since, until=base.until, days=base.days, label=base.label,
                                stops=len(stops_in(orders, base))),
        numbers=numbers(orders, week, base),
        open_stops=[FocusOpenStopOut(id=i.id, title=i.title, severity=i.severity, status=i.status,
                                     started_at=i.started_at, machine_id=i.machine_id, machine=i.machine,
                                     fault_code=i.fault_code) for i in open_stops],
        fix_first=fix_first(orders, today), notes=notes(orders, week, base))
