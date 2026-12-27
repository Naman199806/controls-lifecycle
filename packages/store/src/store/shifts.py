"""Shift handover and daily meeting repository (brief 93). Line-first: every row belongs to one line.

* ``line_shift_calendar``: the line's shifts (local time, IANA zone), planned output per shift and its fixed
  SQDC thresholds. Shapes are validated by ``rules.shift`` in the service before they reach this module.
* ``shift_report``: one per line and shift window. ``save_draft`` stores what the fixed rules built (facts with
  ids) and the narrative; a rebuild keeps a person's narrative, lead notes and safety count. ``edit_report``
  records every change in ``edits``. ``sign`` (outgoing lead; needs the safety count, 0 is fine) freezes the
  report; ``acknowledge`` (the incoming lead, a different person) closes the handover.
* ``meeting_action``: actions raised in the daily meeting. Linked to an incident action (brief 88) it IS that
  action: title, status and due date are read from and written to ``incident_action``.
* Window readers for the report (incidents, handover notes, parts used, process flags, open incident actions)
  read other modules' tables, scoped to the line's machines.

Read-only toward the plant: nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from parser import normalize_catalog_number

from . import incidents as _incidents
from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .not_read import line_not_read, merge_not_read
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

CATEGORIES = ("safety", "quality", "delivery", "cost", "other")
ACTION_STATUSES = ("open", "done", "cancelled")
REPORT_STATUSES = ("draft", "signed", "acknowledged")
MAX_SHIFTS = 6
MAX_FACT_ROWS = 200
MAX_EDITS = 200
MAX_ACTIONS = 300


class _Unset:
    def __repr__(self) -> str:
        return "UNSET"


UNSET: Any = _Unset()


# ---- records ------------------------------------------------------------------------------

@dataclass(frozen=True)
class CalendarRow:
    line_id: UUID
    tz: str
    shifts: list[dict[str, Any]]
    planned_output: Optional[int]
    thresholds: dict[str, Any]
    updated_by: Optional[UUID]
    updated_at: datetime


@dataclass(frozen=True)
class Report:
    id: UUID
    line_id: UUID
    line_name: str
    shift_name: str
    shift_day: date
    start_at: datetime
    end_at: datetime
    status: str
    sections: dict[str, Any]
    narrative: dict[str, Any]
    narrative_status: Optional[str]
    model: Optional[str]
    lead_notes: Optional[str]
    safety: dict[str, Any]
    edits: list[dict[str, Any]]
    built_at: datetime
    built_by: Optional[UUID]
    signed_by: Optional[UUID]
    signed_name: Optional[str]
    signed_at: Optional[datetime]
    acknowledged_by: Optional[UUID]
    acknowledged_name: Optional[str]
    acknowledged_at: Optional[datetime]
    updated_at: datetime
    not_read: Optional[dict[str, Any]] = None       # what of the shift was not read (brief 358)


@dataclass(frozen=True)
class IncidentFact:
    id: UUID
    title: str
    status: str
    severity: int
    fault_code: Optional[str]
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    started_at: datetime
    resolved_at: Optional[datetime]
    fix_text: Optional[str]


@dataclass(frozen=True)
class HandoverNote:
    id: UUID
    incident_id: UUID
    incident_title: str
    ts: datetime
    text: str
    from_name: Optional[str]
    to_name: Optional[str]


@dataclass(frozen=True)
class PartUsed:
    event_id: UUID
    incident_id: UUID
    incident_title: str
    ts: datetime
    catalog: str
    qty: int


@dataclass(frozen=True)
class ProcessFlag:
    id: UUID
    machine_id: UUID
    machine_name: str
    parameter_name: str
    kind: str
    title: str
    start_ts: datetime
    citation: str


@dataclass(frozen=True)
class MeetingActionIn:
    title: str
    meeting_day: date
    category: str = "other"
    owner_name: Optional[str] = None
    owner_id: Optional[UUID] = None
    due_on: Optional[date] = None
    problem_key: Optional[str] = None
    incident_action_id: Optional[UUID] = None
    shift_report_id: Optional[UUID] = None


@dataclass(frozen=True)
class MeetingAction:
    id: UUID
    line_id: UUID
    title: str
    category: str
    owner_name: Optional[str]
    owner_id: Optional[UUID]
    due_on: Optional[date]
    status: str
    problem_key: Optional[str]
    meeting_day: date
    incident_action_id: Optional[UUID]
    incident_id: Optional[UUID]
    incident_title: Optional[str]
    shift_report_id: Optional[UUID]
    created_by: Optional[UUID]
    created_at: datetime
    done_at: Optional[datetime]

    @property
    def linked(self) -> bool:
        return self.incident_action_id is not None


# ---- helpers ------------------------------------------------------------------------------

def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


def _json(v: Any, default: Any) -> Any:
    if v is None:
        return default
    return json.loads(v) if isinstance(v, str) else v


def _text(v: Optional[str], name: str, limit: int, *, required: bool = False) -> Optional[str]:
    if v is None:
        if required:
            raise _bad(name, f"{name} is required")
        return None
    t = " ".join(v.split()) if "\n" not in v else v.strip()
    if not t:
        if required:
            raise _bad(name, f"{name} is required")
        return None
    if len(t) > limit:
        raise _bad(name, f"{name} is longer than {limit} characters", limit=limit)
    return t


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---- calendar -----------------------------------------------------------------------------

def _map_cal(r: Any) -> CalendarRow:
    return CalendarRow(line_id=r.line_id, tz=r.tz, shifts=_json(r.shifts, []), planned_output=r.planned_output,
                       thresholds=_json(r.thresholds, {}), updated_by=r.updated_by, updated_at=r.updated_at)


def get_calendar(s: TenantSession, line_id: UUID) -> Optional[CalendarRow]:
    require_visible(s, "line", line_id)
    r = one_or_none(s, "select * from line_shift_calendar where line_id = :l", l=line_id)
    return _map_cal(r) if r else None


def set_calendar(s: TenantSession, line_id: UUID, *, tz: str, shifts: Sequence[Mapping[str, Any]],
                 planned_output: Optional[int], thresholds: Mapping[str, Any]) -> CalendarRow:
    """Store the line's calendar (already validated by rules.shift) as a whole; the last write wins."""
    require_visible(s, "line", line_id)
    if not shifts or len(shifts) > MAX_SHIFTS:
        raise _bad("shifts", f"a calendar has 1-{MAX_SHIFTS} shifts")
    if planned_output is not None and planned_output < 0:
        raise _bad("planned_output", "planned output cannot be negative")
    r = one_or_none(s, """
        insert into line_shift_calendar (line_id, tenant_id, tz, shifts, planned_output, thresholds, updated_by)
        values (:l, :t, :tz, cast(:sh as jsonb), :po, cast(:th as jsonb), :u)
        on conflict (line_id) do update set tz = excluded.tz, shifts = excluded.shifts,
          planned_output = excluded.planned_output, thresholds = excluded.thresholds,
          updated_by = excluded.updated_by, updated_at = now()
        returning *""", l=line_id, t=s.tenant_id, tz=_text(tz, "tz", 64, required=True),
                    sh=json.dumps([dict(x) for x in shifts]), po=planned_output, th=json.dumps(dict(thresholds)),
                    u=s.user_id)
    return _map_cal(r)


# ---- reports ------------------------------------------------------------------------------

_R_COLS = ("r.id, r.line_id, l.name as line_name, r.shift_name, r.shift_day, r.start_at, r.end_at, r.status, "
           "r.sections, r.narrative, r.narrative_status, r.model, r.lead_notes, r.safety, r.edits, r.built_at, "
           "r.built_by, r.signed_by, r.signed_name, r.signed_at, r.acknowledged_by, r.acknowledged_name, "
           "r.acknowledged_at, r.updated_at")
_R_FROM = "from shift_report r join line l on l.id = r.line_id"


def _map_report(r: Any) -> Report:
    return Report(
        id=r.id, line_id=r.line_id, line_name=r.line_name, shift_name=r.shift_name, shift_day=r.shift_day,
        start_at=r.start_at, end_at=r.end_at, status=r.status, sections=_json(r.sections, {}),
        narrative=_json(r.narrative, {}), narrative_status=r.narrative_status, model=r.model,
        lead_notes=r.lead_notes, safety=_json(r.safety, {}), edits=_json(r.edits, []), built_at=r.built_at,
        built_by=r.built_by, signed_by=r.signed_by, signed_name=r.signed_name, signed_at=r.signed_at,
        acknowledged_by=r.acknowledged_by, acknowledged_name=r.acknowledged_name, acknowledged_at=r.acknowledged_at,
        updated_at=r.updated_at)


def _with_not_read(s: TenantSession, r: Report) -> Report:
    """What was not read when it was signed (kept in ``sections``) plus what is known to be missing now."""
    now = line_not_read(s, r.line_id, r.start_at, min(r.end_at, _now()))
    return replace(r, not_read=merge_not_read(r.sections.get("not_read"), now))


def get_report(s: TenantSession, report_id: UUID) -> Report:
    r = one_or_none(s, f"select {_R_COLS} {_R_FROM} where r.id = :i", i=report_id)
    if r is None:
        raise StoreNotFound(f"shift report {report_id} not found", details={"table": "shift_report",
                                                                             "id": str(report_id)})
    return _with_not_read(s, _map_report(r))


def find_report(s: TenantSession, line_id: UUID, start_at: datetime) -> Optional[Report]:
    r = one_or_none(s, f"select {_R_COLS} {_R_FROM} where r.line_id = :l and r.start_at = :a", l=line_id, a=start_at)
    return _with_not_read(s, _map_report(r)) if r else None


def list_reports(s: TenantSession, line_id: UUID, *, cursor: Optional[str] = None,
                 limit: Optional[int] = None) -> Page[Report]:
    """Reports of one line, newest shift first (keyset on start_at, id)."""
    require_visible(s, "line", line_id)
    n = clamp_limit(limit)
    key = decode_cursor("shift_report", cursor)
    where, params = ["r.line_id = :l"], {"l": line_id, "lim": n + 1}
    if key is not None:
        where.append("(r.start_at, r.id) < (cast(:at as timestamptz), cast(:aid as uuid))")
        params["at"], params["aid"] = key[0], key[1]
    got = rows(s, f"select {_R_COLS} {_R_FROM} where {' and '.join(where)} "
                  "order by r.start_at desc, r.id desc limit :lim", **params)
    nxt = encode_cursor("shift_report", [got[n - 1].start_at.isoformat(), str(got[n - 1].id)]) if len(got) > n else None
    return Page(items=[_map_report(r) for r in got[:n]], next_cursor=nxt)


def save_draft(s: TenantSession, line_id: UUID, *, shift_name: str, shift_day: date, start_at: datetime,
               end_at: datetime, sections: Mapping[str, Any], narrative: Mapping[str, Any],
               narrative_status: Optional[str], model: Optional[str]) -> Report:
    """Create or rebuild the draft for this line and shift. A signed report is never rebuilt. A narrative a
    person wrote is kept on rebuild (only the AI's own text is replaced)."""
    require_visible(s, "line", line_id)
    if end_at <= start_at:
        raise _bad("end_at", "the shift must end after it starts")
    cur = find_report(s, line_id, start_at)
    if cur is not None and cur.status != "draft":
        raise StoreInvalidTransition("this shift report is signed: it can no longer be rebuilt",
                                     details={"status": cur.status, "allowed": ["draft"]})
    keep_person = cur is not None and cur.narrative.get("origin") == "person"
    params = dict(l=line_id, t=s.tenant_id, sn=_text(shift_name, "shift_name", 40, required=True), sd=shift_day,
                  a=start_at, b=end_at, sec=json.dumps(dict(sections), default=str),
                  nar=json.dumps(dict(narrative), default=str), ns=narrative_status, m=model, u=s.user_id)
    if cur is None:
        execute(s, """
            insert into shift_report (id, tenant_id, line_id, shift_name, shift_day, start_at, end_at, sections,
              narrative, narrative_status, model, built_by)
            values (:id, :t, :l, :sn, :sd, :a, :b, cast(:sec as jsonb), cast(:nar as jsonb), :ns, :m, :u)""",
                id=uuid7(), **params)
    elif keep_person:
        execute(s, """update shift_report set sections = cast(:sec as jsonb), built_at = now(), built_by = :u,
                      updated_at = now() where id = :id""", id=cur.id, sec=params["sec"], u=s.user_id)
    else:
        execute(s, """update shift_report set sections = cast(:sec as jsonb), narrative = cast(:nar as jsonb),
                      narrative_status = :ns, model = :m, built_at = now(), built_by = :u, updated_at = now()
                      where id = :id""", id=cur.id, sec=params["sec"], nar=params["nar"], ns=narrative_status,
                m=model, u=s.user_id)
    got = find_report(s, line_id, start_at)
    assert got is not None
    return got


def _draft(s: TenantSession, report_id: UUID) -> Report:
    cur = get_report(s, report_id)
    if cur.status != "draft":
        raise StoreInvalidTransition("this shift report is signed: it can no longer be changed",
                                     details={"status": cur.status, "allowed": ["draft"]})
    return cur


def edit_report(s: TenantSession, report_id: UUID, *, narrative_text: Any = UNSET, lead_notes: Any = UNSET,
                safety_events: Any = UNSET, safety_notes: Any = UNSET, by_name: Optional[str] = None) -> Report:
    """The outgoing lead's edits before signing. Every changed field is recorded in ``edits``."""
    cur = _draft(s, report_id)
    sets: list[str] = []
    params: dict[str, Any] = {"id": report_id}
    changed: list[str] = []
    if narrative_text is not UNSET:
        txt = _text(narrative_text, "narrative_text", 4000, required=True) or ""
        lines = [ln.strip(" -•\t") for ln in txt.splitlines() if ln.strip(" -•\t")]
        nar = {"origin": "person", "label": "Edited by a person", "text": txt,
               "lines": [{"text": ln, "cites": []} for ln in lines], "dropped": []}
        sets.append("narrative = cast(:nar as jsonb)")
        params["nar"] = json.dumps(nar)
        changed.append("narrative")
    if lead_notes is not UNSET:
        sets.append("lead_notes = :ln")
        params["ln"] = _text(lead_notes, "lead_notes", 4000)
        changed.append("lead_notes")
    if safety_events is not UNSET or safety_notes is not UNSET:
        safety = dict(cur.safety)
        if safety_events is not UNSET:
            if safety_events is None:
                safety.pop("events", None)
            elif not isinstance(safety_events, int) or isinstance(safety_events, bool) or not 0 <= safety_events <= 999:
                raise _bad("safety_events", "safety events is a whole number from 0 to 999")
            else:
                safety["events"] = safety_events
        if safety_notes is not UNSET:
            note = _text(safety_notes, "safety_notes", 1000)
            if note:
                safety["notes"] = note
            else:
                safety.pop("notes", None)
        sets.append("safety = cast(:sf as jsonb)")
        params["sf"] = json.dumps(safety)
        changed.append("safety")
    if not sets:
        return cur
    if len(cur.edits) + len(changed) > MAX_EDITS:
        raise _bad("edits", f"a report keeps at most {MAX_EDITS} edits")
    now = _now().isoformat()
    who = _text(by_name, "by_name", 120)
    entries = [{"at": now, "by": str(s.user_id), "by_name": who, "field": f} for f in changed]
    sets.append("edits = edits || cast(:ed as jsonb)")
    params["ed"] = json.dumps(entries)
    execute(s, f"update shift_report set {', '.join(sets)}, updated_at = now() where id = :id", **params)
    return get_report(s, report_id)


def sign(s: TenantSession, report_id: UUID, name: str) -> Report:
    """The outgoing lead signs: the report is frozen. Needs the safety count (0 is a valid answer)."""
    cur = _draft(s, report_id)
    if not isinstance(cur.safety.get("events"), int):
        raise _bad("safety_events", "report the shift's safety events (0 if none) before signing")
    sections = {**cur.sections, **({"not_read": cur.not_read} if cur.not_read else {})}     # the signed copy keeps it
    execute(s, """update shift_report set status = 'signed', signed_by = :u, signed_name = :n, signed_at = now(),
                  sections = cast(:sec as jsonb), updated_at = now() where id = :id""", id=report_id, u=s.user_id,
            n=_text(name, "name", 120, required=True), sec=json.dumps(sections, default=str))
    return get_report(s, report_id)


def acknowledge(s: TenantSession, report_id: UUID, name: str) -> Report:
    """The incoming lead acknowledges a signed report; it must be someone other than the signer."""
    cur = get_report(s, report_id)
    if cur.status != "signed":
        raise StoreInvalidTransition("only a signed report can be acknowledged",
                                     details={"status": cur.status, "allowed": ["signed"]})
    if cur.signed_by is not None and cur.signed_by == s.user_id:
        raise StoreInvalidTransition("the incoming lead acknowledges, not the person who signed",
                                     details={"status": cur.status})
    execute(s, """update shift_report set status = 'acknowledged', acknowledged_by = :u, acknowledged_name = :n,
                  acknowledged_at = now(), updated_at = now() where id = :id""", id=report_id, u=s.user_id,
            n=_text(name, "name", 120, required=True))
    return get_report(s, report_id)


def safety_by_day(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> dict[date, int]:
    """Safety events the leads reported, summed per production day, for shifts starting in [start, end).
    Only reports that carry a count are included (a day without one has no safety data)."""
    require_visible(s, "line", line_id)
    got = rows(s, """select shift_day, sum((safety->>'events')::int) as n from shift_report
                     where line_id = :l and start_at >= :a and start_at < :b and safety ? 'events'
                     group by shift_day""", l=line_id, a=start, b=end)
    return {r.shift_day: int(r.n) for r in got}


# ---- window facts (read other modules' tables, line-scoped) -------------------------------

def incidents_in_window(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[IncidentFact]:
    """Incidents of the line open at any time in [start, end): started before the end, not resolved before
    the start. Oldest first."""
    require_visible(s, "line", line_id)
    got = rows(s, """
        select i.id, i.title, i.status, i.severity, i.fault_code, i.machine_id, m.name as machine_name,
               i.started_at, i.resolved_at, i.fix_text
        from incident i left join machine m on m.id = i.machine_id
        where (i.line_id = :l or m.line_id = :l) and i.started_at < :b
          and (i.resolved_at is null or i.resolved_at >= :a)
        order by i.started_at, i.id limit :n""", l=line_id, a=start, b=end, n=MAX_FACT_ROWS)
    return [IncidentFact(id=r.id, title=r.title, status=r.status, severity=r.severity, fault_code=r.fault_code,
                         machine_id=r.machine_id, machine_name=r.machine_name, started_at=r.started_at,
                         resolved_at=r.resolved_at, fix_text=r.fix_text) for r in got]


_EV_FROM = ("from incident_event e join incident i on i.id = e.incident_id left join machine m on m.id = i.machine_id "
            "where (i.line_id = :l or m.line_id = :l) and e.ts >= :a and e.ts < :b and e.kind = :k "
            "and not exists (select 1 from incident_event c where c.corrects = e.id)")


def handover_notes(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[HandoverNote]:
    require_visible(s, "line", line_id)
    got = rows(s, f"select e.id, e.incident_id, i.title, e.ts, e.text, e.data {_EV_FROM} order by e.ts, e.id limit :n",
               l=line_id, a=start, b=end, k="handover", n=MAX_FACT_ROWS)
    out = []
    for r in got:
        d = _json(r.data, {})
        out.append(HandoverNote(id=r.id, incident_id=r.incident_id, incident_title=r.title, ts=r.ts, text=r.text,
                                from_name=d.get("from"), to_name=d.get("to")))
    return out


def parts_used(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[PartUsed]:
    require_visible(s, "line", line_id)
    got = rows(s, f"select e.id, e.incident_id, i.title, e.ts, e.data {_EV_FROM} order by e.ts, e.id limit :n",
               l=line_id, a=start, b=end, k="part_used", n=MAX_FACT_ROWS)
    out = []
    for r in got:
        d = _json(r.data, {})
        cat = normalize_catalog_number(str(d.get("catalog") or ""))[0] if d.get("catalog") else ""
        if not cat:
            continue
        qty = d.get("qty", 1)
        out.append(PartUsed(event_id=r.id, incident_id=r.incident_id, incident_title=r.title, ts=r.ts, catalog=cat,
                            qty=int(qty) if isinstance(qty, (int, float)) and qty > 0 else 1))
    return out


def process_flags(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[ProcessFlag]:
    """Out-of-spec events and SPC rule flags (rules.spc, stored by brief 76) on the line's machines that
    started in [start, end)."""
    require_visible(s, "line", line_id)
    got = rows(s, """
        select e.id, e.machine_id, m.name as machine_name, p.name as parameter_name, e.kind, e.title, e.start_ts,
               e.citation
        from process_event e join machine m on m.id = e.machine_id join process_parameter p on p.id = e.parameter_id
        where m.line_id = :l and e.start_ts >= :a and e.start_ts < :b
        order by e.start_ts, e.id limit :n""", l=line_id, a=start, b=end, n=MAX_FACT_ROWS)
    return [ProcessFlag(id=r.id, machine_id=r.machine_id, machine_name=r.machine_name, parameter_name=r.parameter_name,
                        kind=r.kind, title=r.title, start_ts=r.start_ts, citation=r.citation) for r in got]


def open_incident_actions(s: TenantSession, line_id: UUID) -> list[_incidents.Action]:
    """Open incident action items (brief 88) on the line's incidents, soonest due first."""
    require_visible(s, "line", line_id)
    ids = [r.id for r in rows(s, """
        select a.id from incident_action a join incident i on i.id = a.incident_id
        left join machine m on m.id = i.machine_id
        where (i.line_id = :l or m.line_id = :l) and a.status = 'open' and a.deferred_reason is null
        order by a.due_on nulls last, a.id limit :n""", l=line_id, n=MAX_FACT_ROWS)]
    return [_incidents.get_action(s, i) for i in ids]


# ---- meeting actions ----------------------------------------------------------------------

_M_COLS = ("a.id, a.line_id, coalesce(ia.title, a.title) as title, a.category, a.owner_name, "
           "coalesce(ia.owner_id, a.owner_id) as owner_id, case when ia.id is null then a.due_on else ia.due_on end "
           "as due_on, coalesce(ia.status, a.status) as status, a.problem_key, a.meeting_day, a.incident_action_id, "
           "ia.incident_id, i.title as incident_title, a.shift_report_id, a.created_by, a.created_at, "
           "case when ia.id is null then a.done_at else ia.done_at end as done_at")
_M_FROM = ("from meeting_action a left join incident_action ia on ia.id = a.incident_action_id "
           "left join incident i on i.id = ia.incident_id")


def _map_action(r: Any) -> MeetingAction:
    return MeetingAction(id=r.id, line_id=r.line_id, title=r.title, category=r.category, owner_name=r.owner_name,
                         owner_id=r.owner_id, due_on=r.due_on, status=r.status, problem_key=r.problem_key,
                         meeting_day=r.meeting_day, incident_action_id=r.incident_action_id,
                         incident_id=r.incident_id, incident_title=r.incident_title,
                         shift_report_id=r.shift_report_id, created_by=r.created_by, created_at=r.created_at,
                         done_at=r.done_at)


def get_action(s: TenantSession, action_id: UUID) -> MeetingAction:
    r = one_or_none(s, f"select {_M_COLS} {_M_FROM} where a.id = :i", i=action_id)
    if r is None:
        raise StoreNotFound(f"meeting action {action_id} not found", details={"table": "meeting_action",
                                                                               "id": str(action_id)})
    return _map_action(r)


def _incident_line(s: TenantSession, incident_action_id: UUID) -> tuple[Any, Optional[UUID]]:
    ia = _incidents.get_action(s, incident_action_id)
    r = one_or_none(s, """select coalesce(i.line_id, m.line_id) as line_id from incident i
                          left join machine m on m.id = i.machine_id where i.id = :i""", i=ia.incident_id)
    return ia, (r.line_id if r else None)


def add_action(s: TenantSession, line_id: UUID, a: MeetingActionIn) -> MeetingAction:
    """Raise an action in the meeting. With ``incident_action_id`` it becomes the incident action itself:
    its title comes from there, and a due date or owner given here is written to it."""
    require_visible(s, "line", line_id)
    if a.category not in CATEGORIES:
        raise _bad("category", f"category must be one of {list(CATEGORIES)}", allowed=list(CATEGORIES))
    title = _text(a.title, "title", 300, required=a.incident_action_id is None)
    if a.incident_action_id is not None:
        try:
            ia, ia_line = _incident_line(s, a.incident_action_id)
        except StoreNotFound:
            raise _bad("incident_action_id", "that incident action does not exist") from None
        if ia_line != line_id:
            raise _bad("incident_action_id", "that incident action belongs to another line")
        if one_or_none(s, "select 1 from meeting_action where line_id = :l and incident_action_id = :ia",
                       l=line_id, ia=a.incident_action_id):
            raise _bad("incident_action_id", "that incident action is already on this line's meeting list")
        changes: dict[str, Any] = {}
        if a.due_on is not None:
            changes["due_on"] = a.due_on
        if a.owner_id is not None:
            changes["owner_id"] = a.owner_id
        if changes:
            _incidents.update_action(s, ia.id, **changes)
        title = ia.title
    if a.shift_report_id is not None:
        rep = get_report(s, a.shift_report_id)
        if rep.line_id != line_id:
            raise _bad("shift_report_id", "that shift report belongs to another line")
    aid = uuid7()
    execute(s, """
        insert into meeting_action (id, tenant_id, line_id, title, category, owner_name, owner_id, due_on,
          problem_key, meeting_day, incident_action_id, shift_report_id, created_by)
        values (:id, :t, :l, :title, :c, :on, :oid, :due, :pk, :md, :ia, :sr, :u)""",
            id=aid, t=s.tenant_id, l=line_id, title=title, c=a.category,
            on=_text(a.owner_name, "owner_name", 120), oid=a.owner_id,
            due=a.due_on if a.incident_action_id is None else None,
            pk=_text(a.problem_key, "problem_key", 200), md=a.meeting_day, ia=a.incident_action_id,
            sr=a.shift_report_id, u=s.user_id)
    return get_action(s, aid)


def update_action(s: TenantSession, action_id: UUID, *, status: Any = UNSET, owner_name: Any = UNSET,
                  owner_id: Any = UNSET, due_on: Any = UNSET, title: Any = UNSET,
                  category: Any = UNSET) -> MeetingAction:
    cur = get_action(s, action_id)
    if status is not UNSET and status not in ACTION_STATUSES:
        raise _bad("status", f"status must be one of {list(ACTION_STATUSES)}", allowed=list(ACTION_STATUSES))
    if category is not UNSET and category not in CATEGORIES:
        raise _bad("category", f"category must be one of {list(CATEGORIES)}", allowed=list(CATEGORIES))
    sets: list[str] = []
    params: dict[str, Any] = {"id": action_id}
    if owner_name is not UNSET:
        sets.append("owner_name = :on")
        params["on"] = _text(owner_name, "owner_name", 120)
    if category is not UNSET:
        sets.append("category = :c")
        params["c"] = category
    if cur.incident_action_id is not None:
        # The same action as the incident's: write through, so both lists agree.
        changes = {k: v for k, v in (("status", status), ("owner_id", owner_id), ("due_on", due_on),
                                     ("title", title)) if v is not UNSET}
        if changes:
            _incidents.update_action(s, cur.incident_action_id, **changes)
    else:
        if status is not UNSET:
            sets.append("status = :st")
            sets.append("done_at = now()" if status == "done" else "done_at = null")
            params["st"] = status
        if owner_id is not UNSET:
            sets.append("owner_id = :oid")
            params["oid"] = owner_id
        if due_on is not UNSET:
            sets.append("due_on = :due")
            params["due"] = due_on
        if title is not UNSET:
            sets.append("title = :title")
            params["title"] = _text(title, "title", 300, required=True)
    if sets:
        execute(s, f"update meeting_action set {', '.join(sets)}, updated_at = now() where id = :id", **params)
    return get_action(s, action_id)


def list_actions(s: TenantSession, line_id: UUID, *, closed_since: Optional[date] = None) -> list[MeetingAction]:
    """The line's meeting actions: every open one, plus those closed on or after ``closed_since`` (so the
    board shows what was finished since yesterday). Soonest due first."""
    require_visible(s, "line", line_id)
    got = rows(s, f"""select {_M_COLS} {_M_FROM} where a.line_id = :l
        and (coalesce(ia.status, a.status) = 'open'
             or (cast(:since as date) is not null
                 and coalesce(case when ia.id is null then a.done_at else ia.done_at end, a.updated_at)
                     >= cast(:since as date)))
        order by (case when ia.id is null then a.due_on else ia.due_on end) nulls last, a.id limit :n""",
               l=line_id, since=closed_since, n=MAX_ACTIONS)
    return [_map_action(r) for r in got]


__all__ = [
    "ACTION_STATUSES", "CATEGORIES", "CalendarRow", "HandoverNote", "IncidentFact", "MeetingAction",
    "MeetingActionIn", "PartUsed", "ProcessFlag", "REPORT_STATUSES", "Report", "UNSET", "acknowledge",
    "add_action", "edit_report", "find_report", "get_action", "get_calendar", "get_report", "handover_notes",
    "incidents_in_window", "list_actions", "list_reports", "open_incident_actions", "parts_used", "process_flags",
    "safety_by_day", "save_draft", "set_calendar", "sign", "update_action",
]
