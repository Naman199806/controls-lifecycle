"""Everything about one machine, for the machine card (brief 309). Read only, bounded, tenant scoped (RLS).

Each function feeds one section of ``GET /machines/{id}/summary``; the route decides which run for whom, so a section a
role does not get is never queried. No verdicts here: OEE and spec checks are decided by ``rules`` and the API.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Optional
from uuid import UUID

from . import documents, job_notes, line_members, live, parts_not_read, problem_reports
from ._sql import one_or_none, rows
from .errors import StoreNotFound
from .session import TenantSession

MAX_POINTS = 40
MAX_MODULES = 40
MAX_LIST = 10
ALARM_WINDOW = timedelta(days=7)
MAX_ALARM_EVENTS = 2000


@dataclass(frozen=True)
class Identity:
    machine_id: UUID
    name: str
    line_id: UUID
    line_name: str
    plant_id: UUID
    make: Optional[str]
    model: Optional[str]
    serial_number: Optional[str]
    asset_number: Optional[str]
    from_cmms: bool
    record_updated_at: Optional[datetime]


def identity(s: TenantSession, machine_id: UUID) -> Identity:
    """404 for a missing or other-tenant machine. The typed machine record wins over the imported columns."""
    r = one_or_none(s, """
        select m.id, m.name, m.line_id, l.name as line_name, l.plant_id, m.external_id, m.source_format,
               coalesce(mr.vendor, m.oem) as make, coalesce(mr.model, m.model) as model,
               coalesce(mr.serial_number, m.serial_number) as serial_number, mr.updated_at
        from machine m join line l on l.id = m.line_id
        left join machine_record mr on mr.machine_id = m.id
        where m.id = :m""", m=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return Identity(r.id, r.name, r.line_id, r.line_name, r.plant_id, r.make, r.model, r.serial_number,
                    r.external_id, r.external_id is not None and r.source_format is not None, r.updated_at)


def line_role(s: TenantSession, machine_id: UUID) -> Optional[str]:
    """The caller's role in the line of this machine (brief 193), if they are a member."""
    r = one_or_none(s, "select line_id from machine where id = :m", m=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    member = line_members.my_role(s, r.line_id)
    return member.role if member else None


# ---- live ------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Signal:
    address: str
    role: str
    value: Optional[str]
    unit: Optional[str]
    seen_at: Optional[datetime]


@dataclass(frozen=True)
class Stop:
    state: str
    started_at: datetime
    ended_at: Optional[datetime]
    reason_code: Optional[str]
    reason_text: Optional[str]
    planned: bool


@dataclass(frozen=True)
class Run:
    started_at: datetime
    ended_at: datetime
    good: int
    scrap: int
    ideal_cycle_seconds: float
    shift: Optional[str]


def state(s: TenantSession, machine_id: UUID) -> Optional[live.LiveState]:
    return live.machine_states(s, [machine_id]).get(machine_id)


def signals(s: TenantSession, machine_id: UUID) -> list[Signal]:
    """Confirmed tag mappings with their last value (read from the plant, never written)."""
    return [Signal(r.address, r.role, r.last_value, r.unit, r.last_seen) for r in rows(s, """
        select sm.address, sm.role, sm.last_value, sm.last_seen,
               coalesce(sm.params->>'unit',
                        (select ls.tag_map->>sm.address from live_source ls
                         where ls.machine_id = sm.machine_id and ls.tag_map ? sm.address limit 1)) as unit
        from signal_map sm where sm.machine_id = :m order by sm.role, sm.address limit :n""",
                                                                               m=machine_id, n=MAX_POINTS)]


def open_stop(s: TenantSession, machine_id: UUID) -> Optional[Stop]:
    """The live stop that has not ended, if any."""
    r = one_or_none(s, """
        select coalesce(live_state, 'stopped') as state, started_at, reason_code, reason_text, planned
        from downtime_event where machine_id = :m and is_open order by started_at desc limit 1""", m=machine_id)
    return Stop(r.state, r.started_at, None, r.reason_code, r.reason_text, r.planned) if r else None


def unread(s: TenantSession, line_id: UUID, machine_id: UUID, start: datetime, end: datetime) -> list:
    """One machine's parts made while not read that touch [start, end) (brief 383)."""
    return parts_not_read.for_line(s, line_id, start, end, machine_id)


def runs(s: TenantSession, machine_id: UUID, start: datetime, end: datetime) -> list[Run]:
    return [Run(r.started_at, r.ended_at, r.good_count, r.scrap_count, r.ideal_cycle_seconds, r.shift) for r in rows(s, """
        select started_at, ended_at, good_count, scrap_count, ideal_cycle_seconds, shift from production_counted
        where machine_id = :m and started_at >= :a and started_at < :b order by started_at limit 2000""",
                                                                     m=machine_id, a=start, b=end)]


def stops(s: TenantSession, machine_id: UUID, start: datetime, end: datetime) -> list[Stop]:
    return [Stop(r.state, r.started_at, r.ended_at, r.reason_code, r.reason_text, r.planned) for r in rows(s, """
        select coalesce(live_state, 'stopped') as state, started_at,
               case when is_open then null else ended_at end as ended_at, reason_code, reason_text, planned
        from downtime_counted
        where machine_id = :m and started_at < :b and (is_open or ended_at > :a)
        order by started_at limit 5000""", m=machine_id, a=start, b=end)]


# ---- what to do ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Fix:
    text: str
    source: str                # job_note | problem_report | incident | work_order
    at: Optional[datetime]
    fault_code: Optional[str]


def confirmed_fix(s: TenantSession, machine_id: UUID, fault_code: str) -> Optional[Fix]:
    """The newest fix a PERSON confirmed for this machine and fault code: a confirmed job note, an approved problem
    report, or a resolved incident. Nothing is generated or guessed."""
    found: list[Fix] = []
    for j in job_notes.confirmed_for(s, machine_id, fault_code, limit=1):
        if j.text:
            found.append(Fix(j.text, "job_note", j.confirmed_at, fault_code))
    for c in problem_reports.confirmed_knowledge(s, machine_id=machine_id, fault_code=fault_code, limit=5):
        if c.match == "machine_and_fault_code" and c.permanent_fixes:
            found.append(Fix("; ".join(c.permanent_fixes), "problem_report", c.approved_at, fault_code))
            break
    r = one_or_none(s, """
        select fix_text, resolved_at from incident
        where machine_id = :m and status in ('resolved', 'closed') and fix_text is not null
          and lower(fault_code) = lower(:c)
        order by resolved_at desc, id desc limit 1""", m=machine_id, c=fault_code)
    if r is not None:
        found.append(Fix(r.fix_text, "incident", r.resolved_at, fault_code))
    return max(found, key=lambda f: (f.at is not None, f.at), default=None)


# ---- alarms, controls ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Alarm:
    key: str
    text: str
    severity: Optional[int]
    source: str
    raised_at: datetime
    cleared_at: Optional[datetime]


def alarms(s: TenantSession, machine_id: UUID, now: datetime) -> list[Alarm]:
    """HMI and PLC alarms of the last 7 days, newest first. An alarm with no later 'cleared' event is active."""
    got = rows(s, """
        select source, alarm_key, kind, ts, alarm_text, severity from alarm_event
        where machine_id = :m and ts >= :lo and ts <= :hi order by ts desc, id desc limit :n""",
               m=machine_id, lo=now - ALARM_WINDOW, hi=now, n=MAX_ALARM_EVENTS)
    cleared: dict[tuple[str, str], datetime] = {}
    out: list[Alarm] = []
    for r in got:                                # newest first: a 'cleared' is seen before its 'raised'
        key = (r.source, r.alarm_key)
        if r.kind == "cleared":
            cleared[key] = r.ts
        elif r.kind == "raised":
            out.append(Alarm(r.alarm_key, r.alarm_text, r.severity, r.source, r.ts, cleared.pop(key, None)))
    return out


def robot_documents(s: TenantSession, machine_id: UUID) -> list[Any]:
    return documents.list_for_machine(s, machine_id, limit=20)


@dataclass(frozen=True)
class Module:
    catalog_number: str
    name: Optional[str]
    vendor: Optional[str]
    firmware: Optional[str]
    slot: Optional[int]
    is_controller: bool
    lifecycle: str                      # the library's status, "unknown" when it has none
    lifecycle_source: Optional[str]
    seen_at: datetime


def modules(s: TenantSession, machine_id: UUID) -> list[Module]:
    """Installed PLC and I/O devices with the library's lifecycle status (cited by its source)."""
    return [Module(r.raw_catalog_number, r.name, r.vendor, r.firmware, r.slot, r.is_controller, r.status or "unknown",
                   r.source_url, r.created_at) for r in rows(s, """
        select d.raw_catalog_number, d.name, d.vendor, d.firmware, d.slot, d.is_controller, d.created_at,
               lr.status, lr.source_url
        from device d
        left join lateral (select status, source_url from lifecycle_record
                           where catalog_part_id = d.catalog_part_id
                           order by checked_on desc, id desc limit 1) lr on true
        where d.machine_id = :m order by d.is_controller desc, d.slot nulls last, d.raw_catalog_number limit :n""",
                                                            m=machine_id, n=MAX_MODULES)]


# ---- maintenance, spares, documents, process -------------------------------------------------------------------

@dataclass(frozen=True)
class WorkOrder:
    id: UUID
    external_id: Optional[str]
    description: Optional[str]
    wo_type: str
    opened_at: Optional[datetime]


@dataclass(frozen=True)
class NextPm:
    title: str
    due_at: Optional[datetime]          # None: an active task with an interval that was never done
    interval_days: int


def open_work_orders(s: TenantSession, machine_id: UUID) -> tuple[int, list[WorkOrder]]:
    got = rows(s, """
        select id, external_id, description, wo_type, coalesce(opened_at, opened_on::timestamptz) as opened_at,
               count(*) over () as total
        from work_order where machine_id = :m and closed_at is null
        order by coalesce(opened_at, opened_on::timestamptz) desc nulls last, id limit :n""", m=machine_id, n=MAX_LIST)
    return (got[0].total if got else 0,
            [WorkOrder(r.id, r.external_id, r.description, r.wo_type, r.opened_at) for r in got])


def next_pm(s: TenantSession, machine_id: UUID) -> Optional[NextPm]:
    """The calendar PM due soonest: last done + interval. Never-done tasks come first (due, date unknown)."""
    r = one_or_none(s, """
        select title, interval_days, last_done_at + make_interval(days => interval_days) as due_at
        from pm_task where machine_id = :m and status = 'active' and interval_days is not null
        order by due_at asc nulls first, title limit 1""", m=machine_id)
    return NextPm(r.title, r.due_at, r.interval_days) if r else None


def last_fix(s: TenantSession, machine_id: UUID) -> Optional[Fix]:
    r = one_or_none(s, """
        select * from (
          select 'incident' as source, fix_text as fix, fault_code, resolved_at as at
          from incident where machine_id = :m and status in ('resolved', 'closed') and fix_text is not null
          union all
          select 'work_order' as source, description as fix, failure_code as fault_code, closed_at as at
          from work_order where machine_id = :m and closed_at is not null and wo_type = 'corrective'
            and description is not null
        ) x order by at desc nulls last limit 1""", m=machine_id)
    return Fix(r.fix, r.source, r.at, r.fault_code) if r else None


@dataclass(frozen=True)
class Spare:
    catalog_number: str
    description: Optional[str]
    installed: int
    on_hand: Optional[int]              # None: the plant's storeroom has no row for this part
    min_qty: Optional[int]
    counted_at: Optional[datetime]


def critical_spares(s: TenantSession, machine_id: UUID, plant_id: UUID) -> list[Spare]:
    return [Spare(r.raw_catalog_number, r.description, r.qty_installed, r.on_hand, r.min_qty, r.updated_at)
            for r in rows(s, """
        select mp.raw_catalog_number, mp.description, mp.qty_installed, st.on_hand, st.min_qty, st.updated_at
        from machine_part mp
        left join spare_stock st on st.plant_id = :p and st.catalog_number = mp.catalog_number
             and coalesce(st.series, '') = coalesce(mp.series, '')
        where mp.machine_id = :m and mp.critical
        order by (st.on_hand is null or st.on_hand < st.min_qty) desc, mp.catalog_number limit :n""",
                          m=machine_id, p=plant_id, n=MAX_LIST)]


@dataclass(frozen=True)
class Doc:
    title: str
    kind: str
    link: Optional[str]
    reference: Optional[str]
    added_at: datetime


@dataclass(frozen=True)
class Code:
    code: str
    meaning: str
    usual_fix: Optional[str]
    source: Optional[str]


def record_documents(s: TenantSession, machine_id: UUID) -> list[Doc]:
    return [Doc(r.title, r.kind, r.link, r.reference, r.created_at) for r in rows(s, """
        select title, kind, link, reference, created_at from machine_record_document
        where machine_id = :m order by (kind = 'manual') desc, created_at desc, id limit :n""",
                                                                                   m=machine_id, n=MAX_LIST)]


def fault_codes(s: TenantSession, machine_id: UUID, current: Optional[str]) -> tuple[int, list[Code]]:
    """The machine's own fault codes, the current one first."""
    got = rows(s, """
        select code, meaning, usual_fix, source, count(*) over () as total from machine_record_fault_code
        where machine_id = :m order by (lower(code) = lower(coalesce(cast(:c as text), ''))) desc, code limit :n""",
               m=machine_id, c=current, n=MAX_LIST)
    return (got[0].total if got else 0, [Code(r.code, r.meaning, r.usual_fix, r.source) for r in got])


@dataclass(frozen=True)
class Parameter:
    name: str
    unit: Optional[str]
    value: Optional[float]
    target: Optional[float]
    lsl: Optional[float]
    usl: Optional[float]
    at: Optional[datetime]


def parameters(s: TenantSession, machine_id: UUID) -> list[Parameter]:
    return [Parameter(r.name, r.unit, r.last_value, r.target, r.lsl, r.usl, r.last_ts) for r in rows(s, """
        select name, unit, last_value, target, lsl, usl, last_ts from process_parameter
        where machine_id = :m order by name limit :n""", m=machine_id, n=MAX_POINTS)]


__all__ = ["ALARM_WINDOW", "Alarm", "Code", "Doc", "Fix", "Identity", "Module", "NextPm", "Parameter", "Run", "Signal",
           "Spare", "Stop", "WorkOrder", "alarms", "confirmed_fix", "critical_spares", "fault_codes", "identity",
           "last_fix", "line_role", "modules", "next_pm", "open_stop", "open_work_orders", "parameters",
           "record_documents", "robot_documents", "runs", "signals", "state", "stops"]
