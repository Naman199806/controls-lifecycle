"""GET /machines/{id}/summary?for=card: everything about one machine, trimmed by role on the server (brief 309).

Roles come from the access matrix (brief 230). A section a role does not get is never queried and never sent:

* operator: identity, live, current stop, what to do (the last fix a person confirmed for this fault code);
* technician: plus data points, alarms, controls, maintenance, spares, documents;
* engineer or manager: everything, plus process against spec, OEE trend and losses.

The slow sections (OEE trend, losses) are named in ``later`` and come with ``part=later``. Answers are cached 5 s per
machine and role. Read only: nothing here writes anywhere, and no AI is involved.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from ..core.auth import DEV_USER_ID, Principal, require
from ..core.settings import get_settings
from .. import downtime as downtime_api
from ..db import check_owner, tenant_db
from ..schemas.parts_not_read import PartsNotReadOut
from .access import viewer_of
from .live import LABELS, STALE_AFTER
from .machine_ingest import build_robot_section

log = logging.getLogger("api.machine_summary")
router = APIRouter(tags=["machines"])

Role = Literal["operator", "technician", "engineer"]
FIRST = ("identity", "live", "stop", "what_to_do")
TECH = FIRST + ("data_points", "alarms", "controls", "maintenance", "spares", "documents")
ALL = TECH + ("process", "oee_trend", "losses")
SECTIONS: dict[str, tuple[str, ...]] = {"operator": FIRST, "technician": TECH, "engineer": ALL}
LATER = ("oee_trend", "losses")             # aggregate a week of history: sent by the second call
CACHE_SECONDS = 5.0
CACHE_MAX = 5_000
TREND_DAYS = 7
NOT_DOWN = ("running", "unknown")


# ---- role ------------------------------------------------------------------------------------------------------

def role_from(facts: Any, member_role: Optional[str]) -> Role:
    """Access matrix position -> card role. Without an org chart the line membership, then the old role, decide;
    with neither there is nothing to derive from and the person sees everything (brief 230)."""
    v = viewer_of(facts)
    if v.admin:
        return "engineer"
    if not facts.org_configured:
        if member_role is not None:
            if member_role == "maintenance":
                return "technician"
            return "engineer" if member_role in ("owner", "engineer") else "operator"
        if v.department is None:
            return "engineer"
    if v.level in ("manager", "director"):
        return "engineer"
    if v.department is None or (v.level == "individual" and v.department in ("production", "quality")):
        return "operator"
    if v.department in ("maintenance", "controls"):
        return "technician"
    return "engineer"


# ---- schemas ---------------------------------------------------------------------------------------------------

class Section(BaseModel):
    source: str
    as_of: Optional[datetime] = None
    age_seconds: Optional[int] = None


class IdentitySection(Section):
    name: str
    line_name: str
    make: Optional[str] = None
    model: Optional[str] = None
    serial_number: Optional[str] = None
    asset_number: Optional[str] = None


class LiveSection(Section):
    state: str
    state_label: str
    since: Optional[datetime] = None
    stale: bool
    speed: Optional[float] = None
    speed_unit: Optional[str] = None
    good_today: Optional[int] = None
    scrap_today: Optional[int] = None
    parts_not_read: Optional[PartsNotReadOut] = Field(
        default=None, description="Made today while not read; not in good_today / scrap_today, nor in OEE")
    oee_today: Optional[float] = None


class StopSection(Section):
    active: bool
    state: str
    since: Optional[datetime] = None
    minutes: Optional[int] = None
    reason_code: Optional[str] = None
    reason_text: Optional[str] = None
    fault_code: Optional[str] = None


class WhatToDoSection(Section):
    fault_code: Optional[str] = None
    fix: Optional[str] = None
    fix_source: Optional[str] = None
    note: Optional[str] = None


class DataPoint(BaseModel):
    name: str
    role: str
    value: Optional[str] = None
    unit: Optional[str] = None
    at: Optional[datetime] = None


class DataPointsSection(Section):
    points: list[DataPoint]


class CardAlarm(BaseModel):
    code: str
    text: str
    severity: Optional[str] = None
    origin: Literal["hmi", "robot"]
    raised_at: Optional[datetime] = None
    cleared_at: Optional[datetime] = None


class AlarmsSection(Section):
    active: list[CardAlarm]
    recent: list[CardAlarm]


class Module(BaseModel):
    catalog_number: str
    name: Optional[str] = None
    vendor: Optional[str] = None
    firmware: Optional[str] = None
    slot: Optional[int] = None
    is_controller: bool
    lifecycle: str
    lifecycle_source: Optional[str] = None


class ControlsSection(Section):
    modules: list[Module]


class OpenWorkOrder(BaseModel):
    id: str
    number: Optional[str] = None
    description: Optional[str] = None
    type: str
    opened_at: Optional[datetime] = None


class PmDue(BaseModel):
    title: str
    due_at: Optional[datetime] = None
    interval_days: int


class LastFix(BaseModel):
    text: str
    source: str
    at: Optional[datetime] = None
    fault_code: Optional[str] = None


class MaintenanceSection(Section):
    open_count: int
    open: list[OpenWorkOrder]
    next_pm: Optional[PmDue] = None
    last_fix: Optional[LastFix] = None


class CriticalSpare(BaseModel):
    catalog_number: str
    description: Optional[str] = None
    installed: int
    on_hand: Optional[int] = None
    min_qty: Optional[int] = None
    below_min: bool


class SparesSection(Section):
    items: list[CriticalSpare]


class CardDocument(BaseModel):
    title: str
    kind: str
    link: Optional[str] = None
    reference: Optional[str] = None


class CardFaultCode(BaseModel):
    code: str
    meaning: str
    usual_fix: Optional[str] = None
    source: Optional[str] = None


class DocumentsSection(Section):
    documents: list[CardDocument]
    fault_codes: list[CardFaultCode]
    fault_code_count: int


class CardParameter(BaseModel):
    name: str
    unit: Optional[str] = None
    value: Optional[float] = None
    target: Optional[float] = None
    lsl: Optional[float] = None
    usl: Optional[float] = None
    in_spec: Optional[bool] = None
    at: Optional[datetime] = None


class ProcessSection(Section):
    parameters: list[CardParameter]


class OeeDay(BaseModel):
    day: date
    oee: Optional[float] = None
    availability: Optional[float] = None
    performance: Optional[float] = None
    quality: Optional[float] = None


class OeeTrendSection(Section):
    days: list[OeeDay]


class Loss(BaseModel):
    reason: str
    minutes: float
    stops: int


class LossesSection(Section):
    days: int
    items: list[Loss]


class Sections(BaseModel):
    identity: Optional[IdentitySection] = None
    live: Optional[LiveSection] = None
    stop: Optional[StopSection] = None
    what_to_do: Optional[WhatToDoSection] = None
    data_points: Optional[DataPointsSection] = None
    alarms: Optional[AlarmsSection] = None
    controls: Optional[ControlsSection] = None
    maintenance: Optional[MaintenanceSection] = None
    spares: Optional[SparesSection] = None
    documents: Optional[DocumentsSection] = None
    process: Optional[ProcessSection] = None
    oee_trend: Optional[OeeTrendSection] = None
    losses: Optional[LossesSection] = None


class MachineSummaryOut(BaseModel):
    machine_id: str
    role: Role
    as_of: datetime
    sections: Sections
    later: list[str]


# ---- cache -----------------------------------------------------------------------------------------------------

class TtlCache:
    """A tiny per-process cache with an injectable clock. Keys always carry the tenant."""

    def __init__(self, ttl: float = CACHE_SECONDS, clock: Callable[[], float] = time.monotonic, max_size: int = CACHE_MAX):
        self.ttl, self.clock, self.max = ttl, clock, max_size
        self._items: dict[tuple, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: tuple) -> Any:
        with self._lock:
            hit = self._items.get(key)
        return hit[1] if hit is not None and hit[0] > self.clock() else None

    def put(self, key: tuple, value: Any) -> Any:
        with self._lock:
            if len(self._items) >= self.max:
                self._items.clear()
            self._items[key] = (self.clock() + self.ttl, value)
        return value

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


cache = TtlCache()          # answers, per machine and role
roles = TtlCache()          # card role, per person and machine
people = TtlCache()         # the person's place in the access matrix (not per machine: hovering a line reads it once)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _day_start(raw: Optional[datetime], now: datetime) -> datetime:
    """The plant's local midnight as the caller sends it; 00:00 UTC otherwise, never more than two days back."""
    if raw is not None:
        value = raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
        if now - timedelta(days=2) <= value <= now:
            return value
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _head(source: str, as_of: Optional[datetime], now: datetime) -> dict[str, Any]:
    return {"source": source, "as_of": as_of,
            "age_seconds": None if as_of is None else max(int((now - as_of).total_seconds()), 0)}


def _newest(values) -> Optional[datetime]:
    return max((v for v in values if v is not None), default=None)


def _number(text: Optional[str]) -> Optional[float]:
    try:
        value = float(text)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return value if value == value and abs(value) != float("inf") else None


# ---- builders --------------------------------------------------------------------------------------------------

class _Build:
    """One request's reads; shared inputs (identity, live state, signals) are read once."""

    def __init__(self, s: Any, machine_id: UUID, now: datetime, day_start: datetime):
        from store import machine_summary as repo

        self.repo, self.s, self.id, self.now, self.day = repo, s, machine_id, now, day_start
        self.who = repo.identity(s, machine_id)                 # 404 for another tenant's machine
        self._memo: dict[str, Any] = {}

    def _once(self, key: str, read: Callable[[], Any]) -> Any:
        if key not in self._memo:
            self._memo[key] = read()
        return self._memo[key]

    def signals(self):
        return self._once("signals", lambda: self.repo.signals(self.s, self.id))

    def state(self):
        return self._once("state", lambda: self.repo.state(self.s, self.id))

    def open_stop(self):
        return self._once("open", lambda: self.repo.open_stop(self.s, self.id))

    def current(self) -> tuple[str, Optional[datetime]]:
        st, stop = self.state(), self.open_stop()
        if st is not None and st.state in LABELS:
            return st.state, st.since
        if stop is not None and stop.state in LABELS:
            return stop.state, stop.started_at
        return "unknown", None

    def fault_code(self) -> Optional[str]:
        if self.current()[0] in NOT_DOWN:
            return None
        st, stop = self.state(), self.open_stop()
        for code in (st.reason_code if st else None, stop.reason_code if stop else None,
                     next((x.value for x in self.signals() if x.role == "fault_code"), None)):
            if code and code.strip() not in ("", "0"):
                return code.strip()[:40]
        return None

    def _history(self, start: datetime):
        """Periods and stops of this machine since ``start``, in the KPI rules' own types."""
        from rules.kpi import Period, Stop

        line, mid = str(self.who.line_id), str(self.id)
        runs = self.repo.runs(self.s, self.id, start, self.now)
        periods = [Period(line_id=line, machine_id=mid, shift=r.shift, start=r.started_at, end=r.ended_at, good=r.good,
                          scrap=r.scrap, ideal_cycle_seconds=r.ideal_cycle_seconds) for r in runs]
        stops = [Stop(line_id=line, machine_id=mid, start=x.started_at, end=x.ended_at or self.now, planned=x.planned,
                      reason_code=x.reason_code, reason_text=x.reason_text)
                 for x in self.repo.stops(self.s, self.id, start, self.now) if (x.ended_at or self.now) > x.started_at]
        return runs, periods, stops

    def week(self):
        return self._once("week", lambda: self._history(self.now - timedelta(days=TREND_DAYS)))

    # -- one method per section --

    def identity(self) -> IdentitySection:
        w = self.who
        return IdentitySection(
            **_head("CMMS asset import" if w.from_cmms else "Machine record", w.record_updated_at, self.now),
            name=w.name, line_name=w.line_name, make=w.make, model=w.model, serial_number=w.serial_number,
            asset_number=w.asset_number)

    def live(self) -> LiveSection:
        from rules.kpi import oee
        from rules.signals import parts_not_read

        st, signals = self.state(), self.signals()
        state, since = self.current()
        seen = _newest([st.last_seen if st else None, *(x.seen_at for x in signals)])
        speed = next((x for x in signals if x.role == "speed"), None)
        runs, periods, stops = self._history(self.day)
        figure = oee(periods, stops, str(self.id)).oee if periods else None
        missed = parts_not_read(self.repo.unread(self.s, self.who.line_id, self.id, self.day, self.now),
                                [(self.day, self.now)])
        return LiveSection(
            **_head("PLC tags and production counts", seen, self.now), state=state, state_label=LABELS[state],
            since=since, stale=seen is None or self.now - seen > STALE_AFTER,
            speed=_number(speed.value) if speed else None, speed_unit=speed.unit if speed else None,
            good_today=sum(r.good for r in runs) if runs else None,
            scrap_today=sum(r.scrap for r in runs) if runs else None, oee_today=figure, parts_not_read=missed)

    def stop(self) -> StopSection:
        state, since = self.current()
        active = state not in NOT_DOWN
        st, row = self.state(), self.open_stop()
        started = (row.started_at if row else since) if active else None
        return StopSection(
            **_head("Live stop log", started, self.now), active=active, state=state, since=started,
            minutes=int((self.now - started).total_seconds() // 60) if started else None,
            reason_code=((row.reason_code if row else None) or (st.reason_code if st else None)) if active else None,
            reason_text=((row.reason_text if row else None) or (st.reason_text if st else None)) if active else None,
            fault_code=self.fault_code())

    def what_to_do(self) -> WhatToDoSection:
        code = self.fault_code()
        fix = self.repo.confirmed_fix(self.s, self.id, code) if code else None
        note = None
        if fix is None:
            if self.current()[0] in NOT_DOWN:
                note = "The machine is not stopped."
            elif code is None:
                note = "This stop has no fault code, so no past fix can be matched."
            else:
                note = "No confirmed fix recorded for this fault code yet."
        return WhatToDoSection(**_head("Fixes confirmed by people", fix.at if fix else None, self.now),
                               fault_code=code, fix=fix.text if fix else None,
                               fix_source=fix.source if fix else None, note=note)

    def data_points(self) -> DataPointsSection:
        points = [DataPoint(name=x.address, role=x.role, value=x.value, unit=x.unit, at=x.seen_at)
                  for x in self.signals()]
        return DataPointsSection(**_head("Mapped PLC tags", _newest(p.at for p in points), self.now), points=points)

    def alarms(self) -> AlarmsSection:
        hmi = [CardAlarm(code=a.key, text=a.text, severity=None if a.severity is None else str(a.severity),
                         origin="hmi", raised_at=a.raised_at, cleared_at=a.cleared_at)
               for a in self.repo.alarms(self.s, self.id, self.now)]
        robot = [CardAlarm(code=a.code, text=a.text, severity=a.severity, origin="robot",
                           raised_at=_timestamp(a.occurred_at))
                 for a in build_robot_section(self.repo.robot_documents(self.s, self.id)).last_alarms]
        oldest = datetime.min.replace(tzinfo=timezone.utc)
        both = sorted(hmi + robot, key=lambda a: a.raised_at or oldest, reverse=True)
        return AlarmsSection(
            **_head("HMI alarm events and robot alarm exports", both[0].raised_at if both else None, self.now),
            active=[a for a in hmi if a.cleared_at is None][:10], recent=both[:5])

    def controls(self) -> ControlsSection:
        got = self.repo.modules(self.s, self.id)
        return ControlsSection(
            **_head("Controller project files and parts library", _newest(m.seen_at for m in got), self.now),
            modules=[Module(catalog_number=m.catalog_number, name=m.name, vendor=m.vendor, firmware=m.firmware,
                            slot=m.slot, is_controller=m.is_controller, lifecycle=m.lifecycle,
                            lifecycle_source=m.lifecycle_source) for m in got])

    def maintenance(self) -> MaintenanceSection:
        count, orders = self.repo.open_work_orders(self.s, self.id)
        pm, fix = self.repo.next_pm(self.s, self.id), self.repo.last_fix(self.s, self.id)
        return MaintenanceSection(
            **_head("Work orders and PM plan", _newest([fix.at if fix else None, *(o.opened_at for o in orders)]),
                    self.now),
            open_count=count,
            open=[OpenWorkOrder(id=str(o.id), number=o.external_id, description=o.description, type=o.wo_type,
                                opened_at=o.opened_at) for o in orders],
            next_pm=PmDue(title=pm.title, due_at=pm.due_at, interval_days=pm.interval_days) if pm else None,
            last_fix=LastFix(text=fix.text, source=fix.source, at=fix.at, fault_code=fix.fault_code) if fix else None)

    def spares(self) -> SparesSection:
        got = self.repo.critical_spares(self.s, self.id, self.who.plant_id)
        counted = [x.counted_at for x in got if x.counted_at is not None]
        return SparesSection(
            **_head("Machine parts list and storeroom counts", min(counted, default=None), self.now),
            items=[CriticalSpare(catalog_number=x.catalog_number, description=x.description, installed=x.installed,
                                 on_hand=x.on_hand, min_qty=x.min_qty,
                                 below_min=x.on_hand is None or x.on_hand < (x.min_qty or 0)) for x in got])

    def documents(self) -> DocumentsSection:
        docs = self.repo.record_documents(self.s, self.id)
        count, codes = self.repo.fault_codes(self.s, self.id, self.fault_code())
        return DocumentsSection(
            **_head("Machine record", _newest(d.added_at for d in docs), self.now),
            documents=[CardDocument(title=d.title, kind=d.kind, link=d.link, reference=d.reference) for d in docs],
            fault_codes=[CardFaultCode(code=c.code, meaning=c.meaning, usual_fix=c.usual_fix, source=c.source)
                         for c in codes],
            fault_code_count=count)

    def process(self) -> ProcessSection:
        out = []
        for p in self.repo.parameters(self.s, self.id):
            in_spec = None
            if p.value is not None and (p.lsl is not None or p.usl is not None):
                in_spec = (p.lsl is None or p.value >= p.lsl) and (p.usl is None or p.value <= p.usl)
            out.append(CardParameter(name=p.name, unit=p.unit, value=p.value, target=p.target, lsl=p.lsl, usl=p.usl,
                                     in_spec=in_spec, at=p.at))
        return ProcessSection(**_head("Process data against spec limits", _newest(p.at for p in out), self.now),
                              parameters=out)

    def oee_trend(self) -> OeeTrendSection:
        from rules.kpi import oee_by

        runs, periods, stops = self.week()
        return OeeTrendSection(
            **_head("Production counts and stop log", _newest(r.ended_at for r in runs), self.now),
            days=[OeeDay(day=date.fromisoformat(o.key), oee=o.oee, availability=o.availability,
                         performance=o.performance, quality=o.quality) for o in oee_by(periods, stops, "day")])

    def losses(self) -> LossesSection:
        from store import downtime as downtime_read

        # this machine's part of the line's downtime, from the line's record (brief 364)
        start = self.now - timedelta(days=TREND_DAYS)
        line_id = self.who.line_id
        d = downtime_api.machine_out(downtime_read.line_records(self.s, line_id, start, self.now), self.id, line_id,
                                     start, self.now)
        source = "Work orders, failures" if d.source == "work_orders" else "Stop log, unplanned stops"
        return LossesSection(
            **_head(source, self.now if d.stops else None, self.now),
            days=TREND_DAYS,
            items=[Loss(reason=r.reason or "No reason given", minutes=r.minutes, stops=r.stops) for r in d.reasons[:5]])


def _timestamp(value: str) -> Optional[datetime]:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# ---- route -----------------------------------------------------------------------------------------------------

def _is_machine_caller(principal: Principal) -> bool:
    """API keys are decided by their scopes; the local dev principal acts as an admin (as in routes.access)."""
    return principal.kind == "service" or (principal.user_id == DEV_USER_ID and get_settings().APP_ENV == "dev")


def _person(principal: Principal) -> tuple[str, str]:
    return str(principal.tenant_id), str(principal.user_id)


def card_role(s: Any, principal: Principal, machine_id: UUID) -> Role:
    """This person's card role on this machine. The position is read once per person per TTL; the line membership
    only when there is no org chart to judge by."""
    from store import access, machine_summary as repo

    facts = people.get(_person(principal)) or people.put(_person(principal), access.facts(s))
    member = None
    if not facts.org_configured and not facts.admin:
        member = repo.line_role(s, machine_id)                         # 404 for a hidden machine
    return roles.put((*_person(principal), str(machine_id)), role_from(facts, member))


@router.get("/machines/{machine_id}/summary", response_model=MachineSummaryOut, response_model_exclude_unset=True)
def machine_summary(
    machine_id: UUID,
    for_: Literal["card"] = Query("card", alias="for"),
    part: Literal["first", "later"] = Query("first", description="later: the slow sections named by the first call"),
    day_start: Optional[datetime] = Query(None, description="Start of 'today' (the plant's local midnight)"),
    principal=Depends(require("plant:read")),
) -> MachineSummaryOut:
    check_owner(principal)
    now = _now()
    day = _day_start(day_start, now)
    role: Optional[Role] = "engineer" if _is_machine_caller(principal) else roles.get((*_person(principal), str(machine_id)))

    def key(as_role: Role) -> tuple:
        return str(principal.tenant_id), str(machine_id), as_role, part, day

    if role is not None and (hit := cache.get(key(role))) is not None:
        return hit
    with tenant_db(principal) as s:
        if role is None:
            role = card_role(s, principal, machine_id)
            if (hit := cache.get(key(role))) is not None:
                return hit
        allowed = SECTIONS[role]
        names = [n for n in allowed if (n in LATER) == (part == "later")]
        build = _Build(s, machine_id, now, day)
        sections = {name: getattr(build, name)() for name in names}
    out = MachineSummaryOut(machine_id=str(machine_id), role=role, as_of=now, sections=Sections(**sections),
                            later=[n for n in allowed if n in LATER] if part == "first" else [])
    return cache.put(key(role), out)


__all__ = ["CACHE_SECONDS", "SECTIONS", "TtlCache", "card_role", "role_from", "router"]
