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
from dataclasses import dataclass, replace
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
from .. import downtime as downtime_api
from ..db import tenant_db
from ..deps import require

from rules import downtime as downtime_rule
from store import downtime as downtime_read

router = APIRouter(tags=["focus"])

WEEK_DAYS = 7
BASELINE_DAYS = 30
REPEAT_DAYS = 14
FIX_FIRST_DAYS = 30
MAX_FIX_FIRST = 5
MIN_COMPARE_STOPS = 10
METHOD = (
    "Downtime is unplanned stop minutes added up over the line's machines, from the stop log when it covers the "
    "window and from failure work orders when there is no stop log; the two are never added together "
    "(rules.downtime). Time to repair: downtime divided by the number of stops. Repeat stop: a stop with the same "
    f"fault on the same machine as one in the {REPEAT_DAYS} days before it. This week is the last {WEEK_DAYS} days; "
    f"the baseline week is the {BASELINE_DAYS} days before the pilot started (or before this week when there is no "
    f"pilot), scaled to {WEEK_DAYS} days, from the same source when it covers them. Time to repair is an average, so "
    "it is not scaled.")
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
    downtime: Optional[downtime_api.DowntimeOut] = Field(default=None, description="This week's downtime and source")
    baseline_source: Optional[downtime_api.SourceName] = None
    work_orders_only: Optional[downtime_api.WorkOrdersAloneOut] = Field(
        default=None, description="Set when the baseline is from work orders and this week is from the stop log: both "
        "windows by work orders alone, the baseline scaled to a week. The stop log stays the number")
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


def _bounds(w: Window) -> tuple[datetime, datetime]:
    return (datetime.combine(w.since, time.min, timezone.utc),
            datetime.combine(w.until + timedelta(days=1), time.min, timezone.utc))


def _records(x: Any) -> Any:
    """The line's records; a bare list of work orders counts as a line with no stop log."""
    if hasattr(x, "events"):
        return x
    opened = [o.opened_at for o in x]
    return downtime_rule.LineRecords(orders=list(x), orders_first=min(opened, default=None),
                                     orders_until=max(opened, default=None))


def _orders(records: Any) -> list[lh.WorkOrderIn]:
    return [o if isinstance(o, lh.WorkOrderIn) else
            lh.WorkOrderIn(id=str(o.id), machine_id=str(o.machine_id) if o.machine_id else None, machine=o.machine,
                           opened_at=o.opened_at, closed_at=o.closed_at, failure_code=o.failure_code,
                           description=o.description, downtime_minutes=o.downtime_minutes, type=o.type)
            for o in records.orders]


def week_and_baseline(records: Any, week: Window, base: Window, bounds: Optional[tuple[datetime, datetime]] = None):
    """``rules.downtime``: this week's choice, and the baseline counted from the same source when it can be."""
    records = _records(records)
    now = downtime_rule.choose(records, *(bounds or _bounds(week)))
    before = downtime_rule.choose(records, *_bounds(base), prefer=now.source if now.source != "none" else None)
    return now, before


def log_repeats(records: Any, w: Window) -> int:
    """``repeat_stops`` on the stop log: the same reason on the same machine within 14 days before."""
    return downtime_rule.repeats(downtime_rule.log_stops(records.events), *_bounds(w), REPEAT_DAYS)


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


def numbers(history: Any, week: Window, base: Window,
            bounds: Optional[tuple[datetime, datetime]] = None) -> list[FocusNumberOut]:
    records = _records(history)
    now, before = week_and_baseline(records, week, base, bounds)
    scale = WEEK_DAYS / base.days

    def minutes(d: Any, factor: float = 1.0) -> Optional[float]:
        return None if d.source == "none" else d.minutes * factor

    def repeats(d: Any, w: Window) -> float:
        return float(log_repeats(records, w) if d.source == "stop_log" else repeat_stops(_orders(records), w))

    out = [
        _number("downtime_minutes", "Downtime this week", "minutes", minutes(now), minutes(before, scale)),
        _number("mttr_minutes", "Mean time to repair", "minutes", now.mttr_minutes, before.mttr_minutes),
        _number("repeat_stops", "Repeat stops", "stops", repeats(now, week), repeats(before, base) * scale),
    ]
    if "none" not in (now.source, before.source) and now.source != before.source:
        # two records are not like for like (brief 357): both figures stand, and nothing says better or worse
        out = [n.model_copy(update={"change": None, "better": None}) for n in out]
    return out


def fix_first(history: Any, today: date) -> list[FocusFixFirstOut]:
    records = _records(history)
    w = Window(today - timedelta(days=FIX_FIRST_DAYS - 1), today, "")
    chosen = downtime_rule.choose(records, *_bounds(w))
    minutes = {x.id: downtime_rule.minutes_in(x, *_bounds(w)) for x in chosen.records}
    out = []
    if chosen.source == "stop_log":
        groups: dict[tuple, list] = {}
        for x in chosen.records:
            groups.setdefault((x.machine_id, x.reason_text or x.reason_code or "No reason given"), []).append(x)
        for (machine_id, label), xs in groups.items():
            out.append(FocusFixFirstOut(
                machine_id=UUID(machine_id) if machine_id else None, machine=xs[0].machine_name or "Line",
                fault=label, basis="reason on the stop log", stops=len(xs),
                downtime_minutes=round(sum(minutes[x.id] for x in xs)),
                last_stop=max(_day(x.started_at) for x in xs), evidence=[f"stop:{x.id}" for x in xs]))
    else:
        fails = stops_in(_orders(records), w)
        by_id = {str(o.id): o for o in fails}
        for g in rf.group_orders(fails):
            ms = [by_id[i] for i in g.order_ids]
            out.append(FocusFixFirstOut(
                machine_id=UUID(g.machine_id) if g.machine_id else None, machine=g.machine, fault=g.label,
                basis=g.basis, stops=len(ms), downtime_minutes=round(sum(minutes.get(str(o.id), 0) for o in ms)),
                last_stop=max(_day(o.opened_at) for o in ms), evidence=[f"work_order:{o.id}" for o in ms]))
    out.sort(key=lambda f: (-f.downtime_minutes, -f.stops, f.machine, f.fault))
    return out[:MAX_FIX_FIRST]


def notes(history: Any, week: Window, base: Window,
          bounds: Optional[tuple[datetime, datetime]] = None) -> list[str]:
    now, before = week_and_baseline(history, week, base, bounds)
    got = []
    if before.stops == 0:
        got.append("No stops in the baseline window: import the stop log or CMMS work orders from before the "
                   "pilot to compare.")
    elif before.stops < MIN_COMPARE_STOPS:
        got.append(f"Only {before.stops} stops in the baseline window: compare with care (fewer than {MIN_COMPARE_STOPS}).")
    if "none" not in (now.source, before.source) and now.source != before.source:
        got.append(f"The source changed: the baseline is counted {downtime_rule.source_words([before.source])}, this "
                   f"week {downtime_rule.source_words([now.source])}. The two are not like for like.")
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
        at = datetime.now(timezone.utc)
        if at.date() != today:
            at = datetime.combine(today + timedelta(days=1), time.min, timezone.utc)
        records = downtime_read.line_records(s, line_id, datetime.combine(earliest, time.min, timezone.utc), at, now=at)
        open_stops = cockpit_store.open_incidents(s, line_id)
        scope = scope_of(s, line_id, area)
    elsewhere = 0
    if scope:
        records = replace(records, events=[e for e in records.events if scope.holds(e.machine_id)],
                          orders=[o for o in records.orders if scope.holds(o.machine_id)])
        here = [i for i in open_stops if scope.holds(i.machine_id)]
        elsewhere, open_stops = len(open_stops) - len(here), here
    bounds = (at - timedelta(days=WEEK_DAYS), at)
    week = Window(bounds[0].date(), today, week.label)
    now, before = week_and_baseline(records, week, base, bounds)
    alone = None
    if now.source == downtime_rule.STOP_LOG and before.source == downtime_rule.WORK_ORDERS:
        alone = downtime_api.work_orders_alone(records, bounds, _bounds(base), WEEK_DAYS / base.days)
    return FocusHomeOut(
        downtime=downtime_api.out(now), baseline_source=before.source, work_orders_only=alone,
        area_name=scope.name if scope else None, open_stops_elsewhere=elsewhere,
        line_id=line_id, line_name=line.name, as_of=today,
        week=FocusWindowOut(since=week.since, until=week.until, days=WEEK_DAYS,   # seven times 24 h touch eight dates
                            label=week.label,
                            stops=now.stops),
        baseline=FocusWindowOut(since=base.since, until=base.until, days=base.days, label=base.label,
                                stops=before.stops),
        numbers=numbers(records, week, base, bounds),
        open_stops=[FocusOpenStopOut(id=i.id, title=i.title, severity=i.severity, status=i.status,
                                     started_at=i.started_at, machine_id=i.machine_id, machine=i.machine,
                                     fault_code=i.fault_code) for i in open_stops],
        fix_first=fix_first(records, today), notes=notes(records, week, base, bounds))
