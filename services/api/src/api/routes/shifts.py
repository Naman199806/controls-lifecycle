"""Shift handover and daily meeting autopilot, per line (brief 93).

GET   /lines/{id}/shift-calendar       the line's shifts, plan and SQDC thresholds (a default until one is set)
PUT   /lines/{id}/shift-calendar       set them (checked by rules.shift)
GET   /lines/{id}/shift                current shift, last ended shift and its report (if built), recent reports
GET   /lines/{id}/shift-reports        reports of the line, newest first, cursor paged
POST  /lines/{id}/shift-reports        build a report now: the last ended shift (default), the running shift so
                                       far, or the shift starting at `start`. Auto-build at shift end calls
                                       ``build_due_report`` (see PR notes for the scheduled job).
GET   /shift-reports/{id}              the report: facts by section, SQDC tiles, cited narrative, email text
PATCH /shift-reports/{id}              the outgoing lead's edits (narrative, notes, safety count); all recorded
POST  /shift-reports/{id}/rebuild      rebuild a draft from the latest data
POST  /shift-reports/{id}/sign         the outgoing lead signs (report frozen)
POST  /shift-reports/{id}/acknowledge  the incoming lead acknowledges
GET   /lines/{id}/meeting              daily meeting board: SQDC tiles (last 24 h), 7-day trend, top 3 problems
                                       with owner and due date, actions (carried, overdue in red)
GET   /lines/{id}/meeting-actions      the line's meeting actions
POST  /lines/{id}/meeting-actions      raise one (optionally the same item as an incident action)
PATCH /meeting-actions/{id}            status, owner, due date, title, category

Every number and every red/green comes from fixed rules (rules.shift, rules.kpi); the AI only writes the five
narrative lines, each citing facts and using only their numbers. A person edits and signs. Read-only toward the
plant: nothing is written to a PLC, MES or CMMS; nothing is emailed from here (the text is for copying).
"""
from __future__ import annotations

import logging
import time as _time
from dataclasses import asdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..area_scope import AREA_DESCRIPTION, scope_of, split_of
from .. import downtime as downtime_api
from ..db import tenant_db
from ..deps import require
from ..schemas.not_read import NotReadOut

from rules import downtime as downtime_rule

router = APIRouter(tags=["shifts"])
log = logging.getLogger("api.shifts")

UTC = timezone.utc
MAX_STOPS_SHOWN = 15
TREND_DAYS = 7
DEFAULT_SHIFTS = (("Early", "06:00", "14:00"), ("Late", "14:00", "22:00"), ("Night", "22:00", "06:00"))

TileStatus = Literal["green", "red", "no_data"]
ReportStatus = Literal["draft", "signed", "acknowledged"]
Category = Literal["safety", "quality", "delivery", "cost", "other"]
ActionStatus = Literal["open", "done", "cancelled"]
ActionState = Literal["open", "overdue", "done", "cancelled"]
NarrativeStatus = Literal["ok", "not_configured", "failed", "no_facts", "skipped"]

SECTION_TITLES: tuple[tuple[str, str], ...] = (
    ("output", "Output vs plan"),
    ("oee", "OEE and top losses"),
    ("stops", "Stops"),
    ("incidents", "Incidents and handover notes"),
    ("quality", "Quality"),
    ("process", "Process flags"),
    ("parts", "Parts used"),
    ("actions", "Open actions"),
)


# ---- schemas ------------------------------------------------------------------------------

class ShiftDefIO(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="Local time HH:MM")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="Local time HH:MM; before start = next day")


class ThresholdsIO(BaseModel):
    max_safety_events: int = Field(default=0, ge=0, le=999)
    max_scrap_rate: float = Field(default=0.02, ge=0, le=1)
    max_spec_flags: int = Field(default=0, ge=0, le=999)
    min_attainment: float = Field(default=0.95, ge=0, le=2)
    max_unplanned_minutes: float = Field(default=60.0, ge=0, le=24 * 60)


class CalendarIn(BaseModel):
    tz: str = Field(default="UTC", min_length=1, max_length=64, description="IANA time zone, e.g. Europe/Berlin")
    shifts: list[ShiftDefIO] = Field(min_length=1, max_length=6)
    planned_output: Optional[int] = Field(default=None, ge=0, description="Good units planned per shift")
    thresholds: ThresholdsIO = Field(default_factory=ThresholdsIO)


class CalendarOut(CalendarIn):
    line_id: UUID
    is_default: bool = Field(description="True until the line sets its own calendar")
    updated_at: Optional[datetime] = None


class WindowOut(BaseModel):
    name: str
    day: date
    start: datetime
    end: datetime
    key: str


class TileOut(BaseModel):
    key: Literal["safety", "quality", "delivery", "cost"]
    label: str
    status: TileStatus
    value: Optional[float]
    unit: str
    display: str
    reasons: list[str]
    rule: str = Field(description="The fixed rule that sets red / green, in words")
    source: str


class ShiftFactOut(BaseModel):
    id: str
    label: str = Field(description="Short reference used by the narrative, e.g. F3")
    text: str
    href: Optional[str] = None


class SectionOut(BaseModel):
    key: str
    title: str
    facts: list[ShiftFactOut]


class NarrativeLineOut(BaseModel):
    text: str
    cites: list[str]
    cite_labels: list[str]


class NarrativeOut(BaseModel):
    origin: Literal["ai", "person", "none"]
    label: str
    status: Optional[str]
    message: Optional[str] = None
    lines: list[NarrativeLineOut]
    dropped: list[str]
    model: Optional[str] = None


class ShiftSafetyOut(BaseModel):
    events: Optional[int] = None
    notes: Optional[str] = None


class EditOut(BaseModel):
    at: str
    by: Optional[str] = None
    by_name: Optional[str] = None
    field: str


class RefOut(BaseModel):
    id: UUID
    name: str


class ShiftReportOut(BaseModel):
    id: UUID
    href: str
    line: RefOut
    shift_name: str
    shift_day: date
    start_at: datetime
    end_at: datetime
    status: ReportStatus
    tiles: list[TileOut]
    numbers: dict[str, Any] = Field(description="The roll-up the tiles judge (rules.shift)")
    sections: list[SectionOut]
    downtime: Optional[downtime_api.DowntimeOut] = Field(
        default=None, description="The shift's downtime and its source; null on reports built before brief 357")
    narrative: NarrativeOut
    lead_notes: Optional[str]
    safety: ShiftSafetyOut
    edits: list[EditOut]
    built_at: datetime
    not_read: Optional[NotReadOut] = Field(default=None, description="What of the shift was not read, or null")
    signed_name: Optional[str]
    signed_at: Optional[datetime]
    acknowledged_name: Optional[str]
    acknowledged_at: Optional[datetime]
    can_edit: bool
    can_sign: bool
    can_acknowledge: bool
    summary_text: str = Field(description="Plain, email-ready text (copy it; nothing is sent from here)")


class ShiftAreaOut(BaseModel):
    area_id: str
    area_name: str
    machines: int
    total: int
    stops: int
    downtime_seconds: int
    mttr_minutes: Optional[float] = None
    scrap: int
    sections: list[SectionOut]


class ReportListItem(BaseModel):
    id: UUID
    href: str
    shift_name: str
    shift_day: date
    start_at: datetime
    end_at: datetime
    status: ReportStatus
    red_tiles: list[str]


class ReportPage(BaseModel):
    items: list[ReportListItem]
    next_cursor: Optional[str] = None


class ShiftOverviewOut(BaseModel):
    line: RefOut
    calendar: CalendarOut
    now: datetime
    current: Optional[WindowOut]
    last_ended: Optional[WindowOut]
    last_report: Optional[ReportListItem]
    needs_build: bool = Field(description="The last ended shift has no report yet: build it")
    reports: list[ReportListItem]


class ShiftBuildIn(BaseModel):
    shift: Literal["last", "current"] = "last"
    start: Optional[datetime] = Field(default=None, description="Start of a specific shift window (UTC)")


class ReportEditIn(BaseModel):
    narrative_text: Optional[str] = Field(default=None, max_length=4000)
    lead_notes: Optional[str] = Field(default=None, max_length=4000)
    safety_events: Optional[int] = Field(default=None, ge=0, le=999)
    safety_notes: Optional[str] = Field(default=None, max_length=1000)
    by_name: Optional[str] = Field(default=None, max_length=120)


class SignIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class MeetingActionIn(BaseModel):
    title: str = Field(default="", max_length=300)
    category: Category = "other"
    owner_name: Optional[str] = Field(default=None, max_length=120)
    due_on: Optional[date] = None
    problem_key: Optional[str] = Field(default=None, max_length=200)
    incident_action_id: Optional[UUID] = None
    shift_report_id: Optional[UUID] = None


class MeetingActionPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    category: Optional[Category] = None
    owner_name: Optional[str] = Field(default=None, max_length=120)
    due_on: Optional[date] = None
    status: Optional[ActionStatus] = None


class MeetingActionOut(BaseModel):
    id: UUID
    title: str
    category: Category
    owner_name: Optional[str]
    due_on: Optional[date]
    status: ActionStatus
    state: ActionState = Field(description="overdue = open past its due day (red on the board)")
    carried: bool = Field(description="Raised in an earlier meeting and still open")
    problem_key: Optional[str]
    meeting_day: date
    incident_action_id: Optional[UUID]
    incident_id: Optional[UUID]
    incident_title: Optional[str]
    incident_href: Optional[str]
    created_at: datetime
    done_at: Optional[datetime]


class MeetingActionPage(BaseModel):
    items: list[MeetingActionOut]


class ProblemOut(BaseModel):
    key: str
    label: str
    machine_id: Optional[str]
    machine_name: Optional[str]
    machine_href: Optional[str]
    reason_code: Optional[str]
    reason_text: Optional[str]
    minutes: float
    events: int
    action: Optional[MeetingActionOut] = Field(description="The open meeting action on this problem, if any")


class TrendDayOut(BaseModel):
    day: date
    statuses: dict[str, TileStatus]


class IncidentActionOut(BaseModel):
    id: UUID
    title: str
    due_on: Optional[date]
    incident_id: UUID
    incident_title: str
    incident_href: str


class MeetingBoardOut(BaseModel):
    downtime: Optional[downtime_api.DowntimeOut] = Field(default=None, description="Last 24 h, with its source")
    line: RefOut
    today: date
    window_start: datetime
    window_end: datetime
    tiles: list[TileOut]
    numbers: dict[str, Any]
    trend: list[TrendDayOut]
    problems: list[ProblemOut]
    actions: list[MeetingActionOut]
    overdue: int
    carried: int
    incident_actions: list[IncidentActionOut] = Field(
        description="Open incident action items on this line not yet on the meeting list")
    last_report: Optional[ReportListItem]
    calendar_is_default: bool


# ---- calendar helpers -----------------------------------------------------------------------

def _hm(v: str) -> time:
    h, m = v.split(":")
    return time(int(h), int(m))


def _calendar_in(raw: Any, line_id: UUID) -> CalendarOut:
    if raw is None:
        return CalendarOut(line_id=line_id, is_default=True, tz="UTC",
                           shifts=[ShiftDefIO(name=n, start=a, end=b) for n, a, b in DEFAULT_SHIFTS],
                           planned_output=None, thresholds=ThresholdsIO())
    return CalendarOut(line_id=line_id, is_default=False, tz=raw.tz, shifts=[ShiftDefIO(**x) for x in raw.shifts],
                       planned_output=raw.planned_output, thresholds=ThresholdsIO(**raw.thresholds),
                       updated_at=raw.updated_at)


def _rules_calendar(c: CalendarIn):
    from rules import shift as rs

    return rs.Calendar(tz=c.tz, shifts=tuple(rs.ShiftDef(name=x.name.strip(), start=_hm(x.start), end=_hm(x.end))
                                             for x in c.shifts), planned_output=c.planned_output)


def _thresholds(c: CalendarIn):
    from rules import shift as rs

    return rs.Thresholds(**c.thresholds.model_dump())


def _window_out(w: Any) -> Optional[WindowOut]:
    if w is None:
        return None
    return WindowOut(name=w.name, day=w.day, start=w.start, end=w.end, key=w.key)


def _now(raw: Optional[str]) -> datetime:
    if not raw:
        return datetime.now(UTC)
    try:
        v = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, "now must be an ISO 8601 date-time") from None
    return v.replace(tzinfo=UTC) if v.tzinfo is None else v.astimezone(UTC)


# ---- shared readers -------------------------------------------------------------------------

def _repo():
    from store import shifts  # not re-exported by store/__init__ yet (see PR notes)

    return shifts


def _kpi_inputs(s: Any, line_id: UUID, start: datetime, end: datetime):
    from store import kpis as kpi_store  # not re-exported by store/__init__ yet

    from .kpis import _machine_names, _periods, _stops

    runs = kpi_store.runs_for_line(s, line_id, start, end)
    events = kpi_store.events_for_line(s, line_id, start, end)
    return _periods(runs), _stops(events), _machine_names(s, events), events


def _unread(s: Any, line_id: UUID, start: datetime, end: datetime) -> list[Any]:
    """Parts made while not read that touch [start, end) (brief 383)."""
    from store import kpis as kpi_store

    return kpi_store.unread_rows(s, line_id, start, end)


def _line_name(s: Any, line_id: UUID) -> str:
    import store

    return store.lines.get(s, line_id).name


def _tile_out(t: Any) -> TileOut:
    return TileOut(key=t.key, label=t.label, status=t.status, value=t.value, unit=t.unit, display=t.display,
                   reasons=list(t.reasons), rule=t.rule, source=t.source)


def _numbers(r: Any) -> dict[str, Any]:
    d = asdict(r)
    d["start"], d["end"] = r.start.isoformat(), r.end.isoformat()
    return d


def _fmt_min(m: float) -> str:
    if m >= 60:
        h, rest = divmod(round(m), 60)
        return f"{h} h {rest} min" if rest else f"{h} h"
    return f"{m:g} min"


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _hhmm(ts: datetime) -> str:
    return ts.astimezone(UTC).strftime("%H:%M")


# ---- report building (fixed rules) ----------------------------------------------------------

def _build_facts(s: Any, line_id: UUID, window: Any, cal: CalendarIn, scope: Any = None) -> dict[str, Any]:
    """Read the shift's data and turn it into numbered facts per section, plus the SQDC tiles. No AI."""
    from rules import shift as rs
    from rules import signals as sg

    repo = _repo()
    start, end = window.start, window.end
    periods, stops, names, events = _kpi_inputs(s, line_id, start, end)
    missed = _unread(s, line_id, start, end)
    down = downtime_api.of_line(s, line_id, start, end)
    names.update({x.machine_id: x.machine_name for x in down.records if x.machine_name})
    flags = repo.process_flags(s, line_id, start, end)
    whole = (periods, stops)
    keep, incident_ok = (lambda machine_id: True), (lambda incident_id: True)
    if scope:                                   # the same rows, kept to one area (brief 346)
        from store import line_areas

        of_incident = line_areas.incident_machines(s, line_id)
        keep = scope.holds

        def incident_ok(incident_id: Any) -> bool:
            return scope.holds(of_incident.get(str(incident_id)))

        periods = [p for p in periods if keep(p.machine_id)]
        stops = [x for x in stops if keep(x.machine_id)]
        events = [e for e in events if keep(e.machine_id)]
        flags = [f for f in flags if keep(f.machine_id)]
        missed = [r for r in missed if keep(r.machine_id)]
    nr = sg.parts_not_read(missed, [(start, end)])
    cur_report = repo.find_report(s, line_id, start)
    safety = cur_report.safety.get("events") if cur_report else None
    roll = rs.rollup(periods, stops, start=start, end=end, planned_output=rs.planned_for(_rules_calendar(cal), start, end),
                     safety_events=safety or 0, safety_reported=isinstance(safety, int),
                     spec_flags=sum(1 for f in flags if f.kind == "out_of_spec"),
                     spc_flags=sum(1 for f in flags if f.kind == "spc_rule"), parts_not_read=nr)
    tiles = rs.sqdc_tiles(roll, _thresholds(cal))
    facts: dict[str, list[dict[str, Any]]] = {k: [] for k, _ in SECTION_TITLES}

    def add(section: str, fid: str, text: str, href: Optional[str] = None) -> None:
        facts[section].append({"id": fid, "text": text, "href": href})

    kpis_href = f"/lines/{line_id}/kpis"
    if scope:
        pass                                    # output and OEE are the whole line's: not split by area
    elif roll.has_counts:
        plan = (f" of {roll.planned_output} planned ({_pct(roll.attainment)})" if roll.planned_output
                else " (no plan set for this line)")
        inside, across = sg.not_read_words(nr)
        add("output", "output", f"Output {roll.good + (nr['good'] if nr else 0)} good units{plan}{inside}{across}",
            kpis_href)
        if roll.oee is not None:
            add("oee", "oee", f"OEE {_pct(roll.oee)}: availability {_pct(roll.availability)}, performance "
                              f"{_pct(roll.performance)}, quality {_pct(roll.quality)}", kpis_href)
    else:
        add("output", "output", "No production counts imported for this shift", kpis_href)
    if not scope:
        add("oee", "downtime", f"Downtime {_fmt_min(down.minutes)} in {down.stops} stops, "
                               f"{downtime_rule.source_words([down.source])}; time with a machine stopped "
                               f"{_fmt_min(down.stopped_minutes)}; planned stops {_fmt_min(roll.planned_minutes)}",
            kpis_href)
    lost = [x for x in downtime_api.kpi_stops(down) if keep(x.machine_id)]
    for i, p in enumerate(rs.top_problems(lost, start=start, end=end), 1):
        mname = names.get(p.machine_id or "", None) or ("Line" if not p.machine_id else p.machine_id)
        reason = p.reason_text or p.reason_code or "No reason given"
        add("oee", f"loss-{i}", f"Top loss {i}: {mname}, {reason}, {_fmt_min(p.minutes)} in {p.events} stops",
            f"/machines/{p.machine_id}" if p.machine_id else kpis_href)
    unplanned = sorted((x for x in down.records if keep(x.machine_id)),
                       key=lambda e: (-(min(e.ended_at, end) - max(e.started_at, start)).total_seconds(), str(e.id)))
    for e in unplanned[:MAX_STOPS_SHOWN]:
        mins = round((min(e.ended_at, end) - max(e.started_at, start)).total_seconds() / 60, 1)
        who = e.machine_name or (names.get(str(e.machine_id)) if e.machine_id else None) or "Line"
        add("stops", f"stop-{e.id}", f"{_hhmm(e.started_at)} {who}: {e.reason_text or e.reason_code or 'no reason'}, "
                                     f"{mins:g} min", f"/machines/{e.machine_id}" if e.machine_id else kpis_href)
    if len(unplanned) > MAX_STOPS_SHOWN:
        add("stops", "stops-more", f"{len(unplanned) - MAX_STOPS_SHOWN} shorter stops not listed", kpis_href)
    for i in (x for x in repo.incidents_in_window(s, line_id, start, end) if keep(x.machine_id)):
        state = ("resolved" if i.resolved_at and i.resolved_at < end else "open")
        fix = f"; repair: {i.fix_text}" if state == "resolved" and i.fix_text else ""
        add("incidents", f"inc-{i.id}", f"Incident {state}: {i.title} on {i.machine_name or 'the line'}"
                                        f"{f' ({i.fault_code})' if i.fault_code else ''}, severity {i.severity}{fix}",
            f"/incidents/{i.id}")
    for h in (x for x in repo.handover_notes(s, line_id, start, end) if incident_ok(x.incident_id)):
        who = f"{h.from_name} to {h.to_name}" if h.from_name and h.to_name else "handover"
        add("incidents", f"hand-{h.id}", f"Handover ({who}) on {h.incident_title}: {h.text}",
            f"/incidents/{h.incident_id}")
    if roll.scrap_rate is not None and not scope:
        missed_scrap = nr["reject"] if nr else 0
        more = f"; {missed_scrap} more while not read, not in that share" if missed_scrap else ""
        add("quality", "scrap", f"Scrap {roll.scrap} units ({_pct(roll.scrap_rate)} of output){more}", kpis_href)
    for f in flags:
        kind = "Out of spec" if f.kind == "out_of_spec" else "SPC flag"
        add("process", f"flag-{f.id}", f"{kind} at {_hhmm(f.start_ts)}: {f.machine_name}, {f.parameter_name}: "
                                        f"{f.title}", f"/machines/{f.machine_id}/process")
    for p in (x for x in repo.parts_used(s, line_id, start, end) if incident_ok(x.incident_id)):
        add("parts", f"part-{p.event_id}", f"Part used: {p.catalog} x{p.qty} on {p.incident_title}",
            f"/incidents/{p.incident_id}")
    for a in (x for x in repo.open_incident_actions(s, line_id) if incident_ok(x.incident_id)):
        due = f", due {a.due_on.isoformat()}" if a.due_on else ""
        add("actions", f"iact-{a.id}", f"Open action: {a.title} ({a.incident_title}){due}", f"/incidents/{a.incident_id}")
    linked = {a.id for a in repo.open_incident_actions(s, line_id)}
    for m in repo.list_actions(s, line_id):
        if m.incident_action_id in linked or (scope and not incident_ok(m.incident_id)):
            continue
        due = f", due {m.due_on.isoformat()}" if m.due_on else ""
        owner = f", owner {m.owner_name}" if m.owner_name else ""
        add("actions", f"mact-{m.id}", f"Open meeting action: {m.title}{owner}{due}", f"/lines/{line_id}/meeting")
    sections = [{"key": k, "title": t, "facts": facts[k]} for k, t in SECTION_TITLES]
    return {"downtime": downtime_api.out(down).model_dump(mode="json"),
            "window": {"name": window.name, "day": window.day.isoformat(), "start": start.isoformat(),
                       "end": end.isoformat()},
            "numbers": _numbers(roll), "tiles": [asdict(t) for t in tiles], "sections": sections}


def _area_view(s: Any, report: Any, line_id: UUID, split: Any, scope: Any) -> "ShiftAreaOut":
    """One area of a shift report: its numbers (the same rule as /area-numbers) and its own facts."""
    from types import SimpleNamespace

    from rules import line_areas as la

    start, end = report.start_at, report.end_at
    periods, stops, _, _ = _kpi_inputs(s, line_id, start, end)
    got = next(a for a in la.area_numbers(split, stops, periods, start=start, end=end).areas if a.area_id == scope.id)
    window = SimpleNamespace(name=report.shift_name, day=report.shift_day, start=start, end=end)
    built = _build_facts(s, line_id, window, _load_calendar(s, line_id), scope)
    sections, n = [], 0
    for sec in built["sections"]:
        out = []
        for f in sec["facts"]:
            n += 1
            out.append(ShiftFactOut(id=f["id"], label=f"F{n}", text=f["text"], href=f.get("href")))
        sections.append(SectionOut(key=sec["key"], title=sec["title"], facts=out))
    return ShiftAreaOut(area_id=scope.id, area_name=scope.name, machines=len(scope.machine_ids), total=scope.total,
                        stops=got.stops, downtime_seconds=got.downtime_seconds, mttr_minutes=got.mttr_minutes,
                        scrap=got.scrap, sections=sections)


def _flat_facts(sections: list[dict[str, Any]]):
    from ai.features.shift_report import Fact

    return tuple(Fact(id=f["id"], section=sec["key"], text=f["text"]) for sec in sections for f in sec["facts"])


def get_shift_llm():
    """The provider, or None when none is configured (the report's facts stand on their own then)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


def _log_usage(principal: Any, model: Optional[str], usage: Any, latency_ms: int) -> None:
    import store
    from ai.features.shift_report import FEATURE

    from .. import db

    if not model or not (usage.input_tokens or usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=model,
                                      input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the request
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


def _load_calendar(s: Any, line_id: UUID) -> CalendarOut:
    return _calendar_in(_repo().get_calendar(s, line_id), line_id)


def build_report(principal: Any, line_id: UUID, window: Any, llm: Any) -> Any:
    """Build (or rebuild) the draft for one shift window: facts by fixed rules, then the cited narrative
    (outside the transaction), then save. A signed report is never rebuilt (409)."""
    from ai.features.shift_report import ShiftContext, narrate

    repo = _repo()
    with tenant_db(principal) as s:
        name = _line_name(s, line_id)
        cal = _load_calendar(s, line_id)
        existing = repo.find_report(s, line_id, window.start)
        if existing is not None and existing.status != "draft":
            from store.errors import StoreInvalidTransition

            raise StoreInvalidTransition("this shift report is signed: it can no longer be rebuilt",
                                         details={"status": existing.status, "allowed": ["draft"]})
        built = _build_facts(s, line_id, window, cal)
    facts = _flat_facts(built["sections"])
    use_ai = llm is not None and principal.has_scope("ai:use")
    started = _time.monotonic()
    ctx = ShiftContext(line=name, shift=window.name, start=window.start, end=window.end, facts=facts)
    r = narrate(llm if use_ai else None, ctx)
    _log_usage(principal, r.model, r.usage, int((_time.monotonic() - started) * 1000))
    status = r.ai_status if (use_ai or llm is None) else "skipped"
    narrative = r.body() if r.ai_status == "ok" else {"origin": "none", "lines": [], "dropped": [],
                                                      "message": r.message}
    with tenant_db(principal) as s:
        return repo.save_draft(s, line_id, shift_name=window.name, shift_day=window.day, start_at=window.start,
                               end_at=window.end, sections=built, narrative=narrative, narrative_status=status,
                               model=r.model)


def build_due_report(principal: Any, line_id: UUID, llm: Any, now: Optional[datetime] = None) -> Optional[Any]:
    """Auto-build at shift end: the last ended shift's report, if it does not exist yet. Idempotent: returns
    None when it already exists or the line has no ended shift. Meant for a scheduled job (see PR notes)."""
    from rules import shift as rs

    now = now or datetime.now(UTC)
    with tenant_db(principal) as s:
        cal = _load_calendar(s, line_id)
        w = rs.last_ended(_rules_calendar(cal), now)
        if w is None or _repo().find_report(s, line_id, w.start) is not None:
            return None
    return build_report(principal, line_id, w, llm)


# ---- report mapping -------------------------------------------------------------------------

_LABEL_PERSON = "Edited by a person"


def report_out(r: Any, principal: Any) -> ShiftReportOut:
    from ai.features.shift_report import LABEL, Fact, ShiftContext, summary_text

    sec = r.sections or {}
    sections_raw = sec.get("sections", [])
    labels: dict[str, str] = {}
    sections: list[SectionOut] = []
    n = 0
    for s_ in sections_raw:
        out = []
        for f in s_["facts"]:
            n += 1
            labels[f["id"]] = f"F{n}"
            out.append(ShiftFactOut(id=f["id"], label=f"F{n}", text=f["text"], href=f.get("href")))
        sections.append(SectionOut(key=s_["key"], title=s_["title"], facts=out))
    nar = r.narrative or {}
    origin = nar.get("origin", "none")
    lines = [NarrativeLineOut(text=ln["text"], cites=list(ln.get("cites", [])),
                              cite_labels=[labels[c] for c in ln.get("cites", []) if c in labels])
             for ln in nar.get("lines", [])]
    label = LABEL if origin == "ai" else _LABEL_PERSON if origin == "person" else "No summary yet"
    narrative = NarrativeOut(origin=origin if origin in ("ai", "person") else "none", label=label,
                             status=r.narrative_status, message=nar.get("message"), lines=lines,
                             dropped=list(nar.get("dropped", [])), model=r.model)
    tiles = [TileOut(**{**t, "reasons": list(t.get("reasons", []))}) for t in sec.get("tiles", [])]
    ctx = ShiftContext(line=r.line_name, shift=r.shift_name, start=r.start_at, end=r.end_at,
                       facts=tuple(Fact(id=f.id, section=s_.key, text=f.text) for s_ in sections for f in s_.facts))
    text = summary_text(ctx, [{"text": ln.text, "cites": ln.cites} for ln in lines], lead_notes=r.lead_notes,
                        signed_name=r.signed_name, acknowledged_name=r.acknowledged_name, status=r.status,
                        origin=origin)
    if isinstance(r.safety.get("events"), int):
        text = text.rstrip("\n") + f"\nSafety events reported by the lead: {r.safety['events']}" + (
            f" ({r.safety['notes']})" if r.safety.get("notes") else "") + "\n"
    unread = getattr(r, "not_read", None)
    if unread:
        from store.not_read import not_read_sentence

        text = text.rstrip("\n") + f"\n{not_read_sentence(unread, 'this shift')}\n"
    me = str(principal.user_id) if principal.user_id else None
    return ShiftReportOut(
        not_read=unread,
        id=r.id, href=f"/lines/{r.line_id}/shift?report={r.id}", line=RefOut(id=r.line_id, name=r.line_name),
        shift_name=r.shift_name, shift_day=r.shift_day, start_at=r.start_at, end_at=r.end_at, status=r.status,
        tiles=tiles, numbers=sec.get("numbers", {}), sections=sections,
        downtime=sec.get("downtime"), narrative=narrative, lead_notes=r.lead_notes,
        safety=ShiftSafetyOut(events=r.safety.get("events"), notes=r.safety.get("notes")),
        edits=[EditOut(**{k: e.get(k) for k in ("at", "by", "by_name", "field")}) for e in r.edits],
        built_at=r.built_at, signed_name=r.signed_name, signed_at=r.signed_at,
        acknowledged_name=r.acknowledged_name, acknowledged_at=r.acknowledged_at,
        can_edit=r.status == "draft", can_sign=r.status == "draft" and isinstance(r.safety.get("events"), int),
        can_acknowledge=r.status == "signed" and (r.signed_by is None or str(r.signed_by) != me),
        summary_text=text)


def _list_item(r: Any) -> ReportListItem:
    tiles = (r.sections or {}).get("tiles", [])
    return ReportListItem(id=r.id, href=f"/lines/{r.line_id}/shift?report={r.id}", shift_name=r.shift_name,
                          shift_day=r.shift_day, start_at=r.start_at, end_at=r.end_at, status=r.status,
                          red_tiles=[t["key"] for t in tiles if t.get("status") == "red"])


def _action_out(a: Any, today: date) -> MeetingActionOut:
    from rules import shift as rs

    return MeetingActionOut(
        id=a.id, title=a.title, category=a.category, owner_name=a.owner_name, due_on=a.due_on, status=a.status,
        state=rs.action_state(a.status, a.due_on, today), carried=a.status == "open" and a.meeting_day < today,
        problem_key=a.problem_key, meeting_day=a.meeting_day, incident_action_id=a.incident_action_id,
        incident_id=a.incident_id, incident_title=a.incident_title,
        incident_href=f"/incidents/{a.incident_id}" if a.incident_id else None, created_at=a.created_at,
        done_at=a.done_at)


def _today(cal: CalendarOut, now: datetime) -> date:
    from zoneinfo import ZoneInfo

    try:
        return now.astimezone(ZoneInfo(cal.tz)).date()
    except Exception:  # noqa: BLE001 - validated on save; fall back to UTC
        return now.astimezone(UTC).date()


def _shift_count(rc: Any, start: datetime, end: datetime) -> float:
    """How many shifts' worth of time the window covers (scales the per-shift downtime limit)."""
    from rules import shift as rs

    n = sum((min(w.end, end) - max(w.start, start)).total_seconds() / (w.end - w.start).total_seconds()
            for w in rs.shift_windows(rc, start, end))
    return round(n, 2) if n > 0 else 1.0


def _bad_calendar(e: Exception) -> HTTPException:
    return HTTPException(422, str(e))


# ---- routes: calendar -----------------------------------------------------------------------

@router.get("/lines/{line_id}/shift-calendar", response_model=CalendarOut)
def get_shift_calendar(line_id: UUID, principal=Depends(require("plant:read"))) -> CalendarOut:
    with tenant_db(principal) as s:
        return _load_calendar(s, line_id)


@router.put("/lines/{line_id}/shift-calendar", response_model=CalendarOut)
def set_shift_calendar(line_id: UUID, body: CalendarIn, principal=Depends(require("plant:write"))) -> CalendarOut:
    from rules import shift as rs

    try:
        rs.validate_calendar(_rules_calendar(body))
        rs.validate_thresholds(_thresholds(body))
    except rs.ShiftCalendarError as e:
        raise _bad_calendar(e) from None
    with tenant_db(principal) as s:
        row = _repo().set_calendar(s, line_id, tz=body.tz, shifts=[x.model_dump() for x in body.shifts],
                                   planned_output=body.planned_output, thresholds=body.thresholds.model_dump())
        return _calendar_in(row, line_id)


# ---- routes: reports ------------------------------------------------------------------------

@router.get("/lines/{line_id}/shift", response_model=ShiftOverviewOut)
def shift_overview(line_id: UUID, now: Optional[str] = Query(default=None, description="ISO 8601; default now"),
                   principal=Depends(require("plant:read"))) -> ShiftOverviewOut:
    from rules import shift as rs

    at = _now(now)
    repo = _repo()
    with tenant_db(principal) as s:
        name = _line_name(s, line_id)
        cal = _load_calendar(s, line_id)
        rc = _rules_calendar(cal)
        cur, last = rs.shift_at(rc, at), rs.last_ended(rc, at)
        last_report = repo.find_report(s, line_id, last.start) if last else None
        recent = repo.list_reports(s, line_id, limit=10).items
    return ShiftOverviewOut(line=RefOut(id=line_id, name=name), calendar=cal, now=at, current=_window_out(cur),
                            last_ended=_window_out(last),
                            last_report=_list_item(last_report) if last_report else None,
                            needs_build=last is not None and last_report is None,
                            reports=[_list_item(r) for r in recent])


@router.get("/lines/{line_id}/shift-reports", response_model=ReportPage)
def list_shift_reports(line_id: UUID, cursor: Optional[str] = None, limit: int = Query(default=20, ge=1, le=100),
                       principal=Depends(require("plant:read"))) -> ReportPage:
    with tenant_db(principal) as s:
        page = _repo().list_reports(s, line_id, cursor=cursor, limit=limit)
    return ReportPage(items=[_list_item(r) for r in page.items], next_cursor=page.next_cursor)


@router.post("/lines/{line_id}/shift-reports", response_model=ShiftReportOut, status_code=201)
def build_shift_report(line_id: UUID, body: ShiftBuildIn, now: Optional[str] = Query(default=None),
                       principal=Depends(require("plant:write")), llm=Depends(get_shift_llm)) -> ShiftReportOut:
    from rules import shift as rs

    at = _now(now)
    with tenant_db(principal) as s:
        rc = _rules_calendar(_load_calendar(s, line_id))
        _line_name(s, line_id)                                # 404 for another tenant's line
    if body.start is not None:
        st = body.start if body.start.tzinfo else body.start.replace(tzinfo=UTC)
        w = next((x for x in rs.shift_windows(rc, st - timedelta(hours=1), st + timedelta(hours=1))
                  if x.start == st.astimezone(UTC)), None)
        if w is None:
            raise HTTPException(422, "No shift of this line's calendar starts at that time")
        if w.start > at:
            raise HTTPException(422, "That shift has not started yet")
    elif body.shift == "current":
        cur = rs.shift_at(rc, at)
        if cur is None:
            raise HTTPException(409, "No shift is running now")
        w = cur
    else:
        w = rs.last_ended(rc, at)
        if w is None:
            raise HTTPException(409, "No shift of this line has ended in the last 7 days")
    r = build_report(principal, line_id, w, llm)
    return report_out(r, principal)


@router.get("/shift-reports/{report_id}", response_model=ShiftReportOut)
def get_shift_report(report_id: UUID, principal=Depends(require("plant:read"))) -> ShiftReportOut:
    with tenant_db(principal) as s:
        return report_out(_repo().get_report(s, report_id), principal)


@router.get("/shift-reports/{report_id}/area", response_model=ShiftAreaOut)
def get_shift_report_area(report_id: UUID, area: str = Query(max_length=64, description=AREA_DESCRIPTION),
                          principal=Depends(require("plant:read"))) -> ShiftAreaOut:
    with tenant_db(principal) as s:
        report = _repo().get_report(s, report_id)
        split, _ = split_of(s, report.line_id)
        scope = scope_of(s, report.line_id, area)
        if scope is None:
            raise HTTPException(404, "that is not an approved area of this line")
        return _area_view(s, report, report.line_id, split, scope)


@router.patch("/shift-reports/{report_id}", response_model=ShiftReportOut)
def edit_shift_report(report_id: UUID, body: ReportEditIn, principal=Depends(require("plant:write"))) -> ShiftReportOut:
    repo = _repo()
    sent = body.model_fields_set - {"by_name"}
    kw = {k: getattr(body, k) for k in sent}
    with tenant_db(principal) as s:
        r = repo.edit_report(s, report_id, by_name=body.by_name, **kw)
        if "safety_events" in sent and r.sections:
            # The safety tile reads the lead's count: refresh it in place (the facts are unchanged).
            from rules import shift as rs

            cal = _load_calendar(s, r.line_id)
            nums = dict(r.sections.get("numbers", {}))
            if nums:
                roll = rs.Rollup(**{**nums, "start": r.start_at, "end": r.end_at,
                                    "safety_events": r.safety.get("events") or 0,
                                    "safety_reported": isinstance(r.safety.get("events"), int)})
                tiles = rs.sqdc_tiles(roll, _thresholds(cal))
                sections = {**r.sections, "numbers": _numbers(roll), "tiles": [asdict(t) for t in tiles]}
                r = repo.save_draft(s, r.line_id, shift_name=r.shift_name, shift_day=r.shift_day, start_at=r.start_at,
                                    end_at=r.end_at, sections=sections, narrative=r.narrative,
                                    narrative_status=r.narrative_status, model=r.model)
        return report_out(r, principal)


@router.post("/shift-reports/{report_id}/rebuild", response_model=ShiftReportOut)
def rebuild_shift_report(report_id: UUID, principal=Depends(require("plant:write")),
                         llm=Depends(get_shift_llm)) -> ShiftReportOut:
    from rules.shift import ShiftWindow

    with tenant_db(principal) as s:
        r = _repo().get_report(s, report_id)
    w = ShiftWindow(name=r.shift_name, day=r.shift_day, start=r.start_at, end=r.end_at)
    return report_out(build_report(principal, r.line_id, w, llm), principal)


@router.post("/shift-reports/{report_id}/sign", response_model=ShiftReportOut)
def sign_shift_report(report_id: UUID, body: SignIn, principal=Depends(require("plant:write"))) -> ShiftReportOut:
    with tenant_db(principal) as s:
        from . import carry as carry_api

        r = _repo().sign(s, report_id, body.name)
        carry_api.on_signed(s, "report", report_id)              # keeps what it was signed with (brief 359)
        return report_out(r, principal)


@router.post("/shift-reports/{report_id}/acknowledge", response_model=ShiftReportOut)
def acknowledge_shift_report(report_id: UUID, body: SignIn,
                             principal=Depends(require("plant:write"))) -> ShiftReportOut:
    with tenant_db(principal) as s:
        return report_out(_repo().acknowledge(s, report_id, body.name), principal)


# ---- routes: meeting ------------------------------------------------------------------------

@router.get("/lines/{line_id}/meeting", response_model=MeetingBoardOut)
def meeting_board(line_id: UUID, now: Optional[str] = Query(default=None, description="ISO 8601; default now"),
                  principal=Depends(require("plant:read"))) -> MeetingBoardOut:
    from rules import shift as rs
    from rules import signals as sg

    at = _now(now)
    repo = _repo()
    start = at - timedelta(hours=24)
    week_start = at - timedelta(days=TREND_DAYS + 1)
    with tenant_db(principal) as s:
        name = _line_name(s, line_id)
        cal = _load_calendar(s, line_id)
        rc, th = _rules_calendar(cal), _thresholds(cal)
        today = _today(cal, at)
        periods, stops, names, _ = _kpi_inputs(s, line_id, week_start, at)
        missed = _unread(s, line_id, week_start, at)
        down = downtime_api.of_line(s, line_id, start, at)
        names.update({x.machine_id: x.machine_name for x in down.records if x.machine_name})
        flags = repo.process_flags(s, line_id, week_start, at)
        safety_days = repo.safety_by_day(s, line_id, week_start, at)
        safety_24 = repo.safety_by_day(s, line_id, start, at)
        actions = repo.list_actions(s, line_id, closed_since=today - timedelta(days=1))
        open_ia = repo.open_incident_actions(s, line_id)
        recent = repo.list_reports(s, line_id, limit=1).items
    roll = rs.rollup(periods, stops, start=start, end=at, planned_output=rs.planned_for(rc, start, at),
                     safety_events=sum(safety_24.values()), safety_reported=bool(safety_24),
                     spec_flags=sum(1 for f in flags if f.kind == "out_of_spec" and f.start_ts >= start),
                     spc_flags=sum(1 for f in flags if f.kind == "spc_rule" and f.start_ts >= start),
                     shifts=_shift_count(rc, start, at), parts_not_read=sg.parts_not_read(missed, [(start, at)]))
    zone_days: dict[date, int] = {}
    from zoneinfo import ZoneInfo

    try:
        z = ZoneInfo(cal.tz)
    except Exception:  # noqa: BLE001
        z = UTC
    for f in flags:
        if f.kind == "out_of_spec":
            d = f.start_ts.astimezone(z).date()
            zone_days[d] = zone_days.get(d, 0) + 1
    trend = rs.daily_trend(rc, periods, stops, th, end=at, days=TREND_DAYS, safety_by_day=safety_days,
                           spec_by_day=zone_days, unread=missed)
    acts = [_action_out(a, today) for a in actions]
    by_problem = {a.problem_key: a for a in acts if a.problem_key and a.status == "open"}
    problems = []
    for p in rs.top_problems(downtime_api.kpi_stops(down), start=start, end=at):
        mname = names.get(p.machine_id) if p.machine_id else None
        problems.append(ProblemOut(
            key=p.key, label=f"{mname or ('Line' if not p.machine_id else p.machine_id)} · "
                             f"{p.reason_text or p.reason_code or 'No reason given'}",
            machine_id=p.machine_id, machine_name=mname,
            machine_href=f"/machines/{p.machine_id}" if p.machine_id else None, reason_code=p.reason_code,
            reason_text=p.reason_text, minutes=p.minutes, events=p.events, action=by_problem.get(p.key)))
    linked = {a.incident_action_id for a in acts if a.incident_action_id}
    return MeetingBoardOut(
        downtime=downtime_api.out(down), line=RefOut(id=line_id, name=name), today=today, window_start=start, window_end=at,
        tiles=[_tile_out(t) for t in rs.sqdc_tiles(roll, th)], numbers=_numbers(roll),
        trend=[TrendDayOut(day=d.day, statuses=d.statuses) for d in trend], problems=problems, actions=acts,
        overdue=sum(1 for a in acts if a.state == "overdue"), carried=sum(1 for a in acts if a.carried),
        incident_actions=[IncidentActionOut(id=a.id, title=a.title, due_on=a.due_on, incident_id=a.incident_id,
                                            incident_title=a.incident_title, incident_href=f"/incidents/{a.incident_id}")
                          for a in open_ia if a.id not in linked],
        last_report=_list_item(recent[0]) if recent else None, calendar_is_default=cal.is_default)


@router.get("/lines/{line_id}/meeting-actions", response_model=MeetingActionPage)
def list_meeting_actions(line_id: UUID, include_closed_days: int = Query(default=0, ge=0, le=31),
                         principal=Depends(require("plant:read"))) -> MeetingActionPage:
    with tenant_db(principal) as s:
        today = _today(_load_calendar(s, line_id), datetime.now(UTC))
        got = _repo().list_actions(s, line_id, closed_since=today - timedelta(days=include_closed_days)
                                   if include_closed_days else None)
    return MeetingActionPage(items=[_action_out(a, today) for a in got])


@router.post("/lines/{line_id}/meeting-actions", response_model=MeetingActionOut, status_code=201)
def add_meeting_action(line_id: UUID, body: MeetingActionIn,
                       principal=Depends(require("plant:write"))) -> MeetingActionOut:
    repo = _repo()
    with tenant_db(principal) as s:
        today = _today(_load_calendar(s, line_id), datetime.now(UTC))
        a = repo.add_action(s, line_id, repo.MeetingActionIn(
            title=body.title, category=body.category, owner_name=body.owner_name, due_on=body.due_on,
            problem_key=body.problem_key, meeting_day=today, incident_action_id=body.incident_action_id,
            shift_report_id=body.shift_report_id))
        return _action_out(a, today)


@router.patch("/meeting-actions/{action_id}", response_model=MeetingActionOut)
def update_meeting_action(action_id: UUID, body: MeetingActionPatch,
                          principal=Depends(require("plant:write"))) -> MeetingActionOut:
    repo = _repo()
    kw = {k: getattr(body, k) for k in body.model_fields_set}
    with tenant_db(principal) as s:
        a = repo.update_action(s, action_id, **kw)
        today = _today(_load_calendar(s, a.line_id), datetime.now(UTC))
        return _action_out(a, today)


__all__ = ["build_due_report", "build_report", "get_shift_llm", "report_out", "router"]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
BuildIn = ShiftBuildIn
FactOut = ShiftFactOut
SafetyOut = ShiftSafetyOut
