"""Line owner cockpit reads (brief 123): everything one screen needs about a line, in small read-only queries.

Nothing here writes, and nothing here decides: ``rules.today`` ranks and ``rules.kpi`` computes. Every function
takes a ``TenantSession`` (RLS limits rows to the caller's company), checks the line is visible (a clean
``StoreNotFound`` for another company's line) and is bounded by ``MAX_ROWS``.

Sources, all existing tables: incident (open on this line or its machines), change_request (waiting for the
caller: brief 121), pm_task (active tasks past their interval), meeting_action (last daily meeting: brief 93),
plc_change (brief 97), process_event (brief 77), merged change requests (line main). Engineering projects
(brief 124) are read only when their tables exist with the columns used here; otherwise ``projects`` and
``milestones_due`` return ``None`` and the caller hides the card.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID

from ._sql import one_or_none, require_visible, rows
from .session import TenantSession

MAX_ROWS = 50
OPEN_PROJECT_EXCLUDED = ("done", "dropped", "cancelled", "closed")


@dataclass(frozen=True)
class OpenIncident:
    id: UUID
    title: str
    severity: int
    status: str
    started_at: datetime
    machine_id: Optional[UUID]
    machine: Optional[str]
    fault_code: Optional[str]


@dataclass(frozen=True)
class WaitingReview:
    id: UUID
    title: str
    safety: bool
    author_name: str
    created_at: datetime


@dataclass(frozen=True)
class PmDue:
    id: UUID
    title: str
    machine_id: UUID
    machine: str
    due_on: date
    interval_days: int


@dataclass(frozen=True)
class MeetingActionRow:
    id: UUID
    title: str
    owner_name: Optional[str]
    due_on: Optional[date]
    meeting_day: date


@dataclass(frozen=True)
class MainChange:
    id: UUID
    title: str
    merged_at: datetime
    approver_name: Optional[str]
    safety: bool


@dataclass(frozen=True)
class PlcChangeRow:
    id: UUID
    machine_id: UUID
    machine: str
    created_at: datetime
    filename: Optional[str]
    summary: dict[str, Any]


@dataclass(frozen=True)
class ParameterEvent:
    id: UUID
    machine_id: UUID
    machine: str
    title: str
    kind: str
    start_ts: datetime


@dataclass(frozen=True)
class ProjectRow:
    id: UUID
    title: str
    status: str
    due_on: Optional[date]
    owner: Optional[str]


@dataclass(frozen=True)
class MilestoneRow:
    id: UUID
    project_id: UUID
    project: str
    title: str
    due_on: date


@dataclass(frozen=True)
class SourceCounts:
    """How much each card's source holds for this line (an empty card says what to connect)."""
    machines: int
    production_rows: int
    downtime_events: int
    incidents: int
    pm_tasks: int
    meeting_actions: int
    plc_versions: int
    devices: int


def _line(s: TenantSession, line_id: UUID) -> None:
    require_visible(s, "line", line_id)


def _present(s: TenantSession, table: str) -> bool:
    return one_or_none(s, "select to_regclass(:n) is not null as ok", n=f"public.{table}").ok is True


def _columns(s: TenantSession, table: str) -> set[str]:
    return {r.column_name for r in rows(s, "select column_name from information_schema.columns "
                                           "where table_schema = 'public' and table_name = :t", t=table)}


def open_incidents(s: TenantSession, line_id: UUID, *, limit: int = MAX_ROWS) -> list[OpenIncident]:
    """Open or monitoring incidents on the line or on one of its machines, newest first."""
    _line(s, line_id)
    got = rows(s, "select i.id, i.title, i.severity, i.status, i.started_at, i.machine_id, m.name as machine, i.fault_code "
                  "from incident i left join machine m on m.id = i.machine_id "
                  "where i.status in ('open', 'monitoring') and (i.line_id = :l or m.line_id = :l) "
                  "order by i.severity, i.started_at desc, i.id limit :n", l=line_id, n=min(limit, MAX_ROWS))
    return [OpenIncident(r.id, r.title, r.severity, r.status, r.started_at, r.machine_id, r.machine, r.fault_code)
            for r in got]


def reviews_waiting(s: TenantSession, line_id: UUID, *, limit: int = MAX_ROWS) -> list[WaitingReview]:
    """Change requests on this line waiting for the calling user: routed to them, still open, not written by
    them and not already reviewed by them."""
    _line(s, line_id)
    got = rows(s, "select c.id, c.title, c.safety, c.author_name, c.created_at from change_request c "
                  "where c.line_id = :l and c.status = 'open' and :u = any(c.reviewers) "
                  "and c.author_id is distinct from :u "
                  "and not exists (select 1 from change_request_review v where v.change_request_id = c.id "
                  "and v.reviewer_id = :u) order by c.created_at, c.id limit :n",
               l=line_id, u=s.user_id, n=min(limit, MAX_ROWS))
    return [WaitingReview(r.id, r.title, r.safety, r.author_name, r.created_at) for r in got]


def pm_due(s: TenantSession, line_id: UUID, as_of: date, *, limit: int = MAX_ROWS) -> list[PmDue]:
    """Active day-interval PM tasks due on or before ``as_of`` (last done + interval; created + interval when
    never done), most overdue first."""
    _line(s, line_id)
    got = rows(s, "select * from (select p.id, p.title, p.machine_id, m.name as machine, p.interval_days, "
                  "(coalesce(p.last_done_at, p.created_at)::date + p.interval_days) as due_on from pm_task p "
                  "join machine m on m.id = p.machine_id where m.line_id = :l and p.status = 'active' "
                  "and p.interval_days is not null) t where t.due_on <= :d order by t.due_on, t.machine, t.id limit :n",
               l=line_id, d=as_of, n=min(limit, MAX_ROWS))
    return [PmDue(r.id, r.title, r.machine_id, r.machine, r.due_on, r.interval_days) for r in got]


def meeting_actions(s: TenantSession, line_id: UUID, *, limit: int = MAX_ROWS) -> list[MeetingActionRow]:
    """Open actions of the line's daily meeting, soonest due first (no due date last)."""
    _line(s, line_id)
    got = rows(s, "select id, title, owner_name, due_on, meeting_day from meeting_action "
                  "where line_id = :l and status = 'open' order by due_on nulls last, meeting_day, id limit :n",
               l=line_id, n=min(limit, MAX_ROWS))
    return [MeetingActionRow(r.id, r.title, r.owner_name, r.due_on, r.meeting_day) for r in got]


def main_changes(s: TenantSession, line_id: UUID, since: datetime, *, limit: int = MAX_ROWS) -> list[MainChange]:
    """Changes merged into line main since ``since``, newest first."""
    _line(s, line_id)
    got = rows(s, "select id, title, merged_at, approver_name, safety from change_request "
                  "where line_id = :l and status = 'merged' and merged_at >= :a order by merged_at desc, id limit :n",
               l=line_id, a=since, n=min(limit, MAX_ROWS))
    return [MainChange(r.id, r.title, r.merged_at, r.approver_name, r.safety) for r in got]


def plc_changes(s: TenantSession, line_id: UUID, since: datetime, *, limit: int = MAX_ROWS) -> list[PlcChangeRow]:
    """PLC program changes (a new uploaded version against the one before) on the line's machines since ``since``."""
    _line(s, line_id)
    got = rows(s, "select c.id, c.machine_id, m.name as machine, c.created_at, v.filename, c.summary "
                  "from plc_change c join machine m on m.id = c.machine_id join plc_version v on v.id = c.to_version_id "
                  "where m.line_id = :l and c.created_at >= :a order by c.created_at desc, c.id limit :n",
               l=line_id, a=since, n=min(limit, MAX_ROWS))
    return [PlcChangeRow(r.id, r.machine_id, r.machine, r.created_at, r.filename,
                         r.summary if isinstance(r.summary, dict) else {}) for r in got]


def parameter_events(s: TenantSession, line_id: UUID, since: datetime, *, limit: int = MAX_ROWS) -> list[ParameterEvent]:
    """Process parameter events (a control-chart rule broke, a value left its limit) on the line since ``since``."""
    _line(s, line_id)
    got = rows(s, "select e.id, e.machine_id, m.name as machine, e.title, e.kind, e.start_ts from process_event e "
                  "join machine m on m.id = e.machine_id where m.line_id = :l and e.start_ts >= :a "
                  "order by e.start_ts desc, e.id limit :n", l=line_id, a=since, n=min(limit, MAX_ROWS))
    return [ParameterEvent(r.id, r.machine_id, r.machine, r.title, r.kind, r.start_ts) for r in got]


def projects(s: TenantSession, line_id: UUID, *, limit: int = MAX_ROWS) -> Optional[list[ProjectRow]]:
    """The line's open projects (brief 124), or ``None`` when that table is not there yet."""
    _line(s, line_id)
    if not _present(s, "project"):
        return None
    have = _columns(s, "project")
    if not {"id", "line_id", "title", "status"} <= have:
        return None
    due = next((c for c in ("due_date", "due_on", "due") if c in have), None)
    owner = "owner_name" if "owner_name" in have else "owner" if "owner" in have else None
    got = rows(s, f"select id, title, status::text as status, {due or 'null::date'} as due_on, "
                  f"{owner or 'null::text'}::text as owner from project where line_id = :l "
                  "and lower(status::text) <> all(:x) order by " + (f"{due} nulls last, " if due else "") + "title, id limit :n",
               l=line_id, x=list(OPEN_PROJECT_EXCLUDED), n=min(limit, MAX_ROWS))
    return [ProjectRow(r.id, r.title, r.status, r.due_on, r.owner) for r in got] or None  # no open projects: hide the card


def milestones_due(s: TenantSession, line_id: UUID, as_of: date, *, limit: int = MAX_ROWS) -> Optional[list[MilestoneRow]]:
    """Milestones of the line's open projects due on or before ``as_of`` and not done, or ``None`` when brief 124's
    tables (or the columns used here) are absent."""
    _line(s, line_id)
    if not (_present(s, "project") and _present(s, "project_milestone")):
        return None
    pc, mc = _columns(s, "project"), _columns(s, "project_milestone")
    due = "due_on" if "due_on" in mc else "due" if "due" in mc else None
    if not ({"id", "line_id", "title", "status"} <= pc and {"id", "project_id", "title"} <= mc and due):
        return None
    open_ = "and m.done_at is null " if "done_at" in mc else "and lower(m.status::text) <> all(array['done', 'dropped']) " \
        if "status" in mc else ""
    got = rows(s, f"select m.id, m.project_id, p.title as project, m.title, m.{due} as due_on from project_milestone m "
                  "join project p on p.id = m.project_id where p.line_id = :l and lower(p.status::text) <> all(:x) "
                  f"{open_}and m.{due} <= :d order by m.{due}, m.id limit :n",
               l=line_id, x=list(OPEN_PROJECT_EXCLUDED), d=as_of, n=min(limit, MAX_ROWS))
    return [MilestoneRow(r.id, r.project_id, r.project, r.title, r.due_on) for r in got]


def source_counts(s: TenantSession, line_id: UUID) -> SourceCounts:
    """Row counts per source, so an empty card can say exactly what to connect or upload."""
    _line(s, line_id)
    r = one_or_none(
        s,
        "select (select count(*) from machine where line_id = :l) as machines, "
        "(select count(*) from production_run where line_id = :l) as runs, "
        "(select count(*) from downtime_event where line_id = :l) as events, "
        "(select count(*) from incident i left join machine m on m.id = i.machine_id "
        " where i.line_id = :l or m.line_id = :l) as incidents, "
        "(select count(*) from pm_task p join machine m on m.id = p.machine_id where m.line_id = :l "
        " and p.status = 'active') as pms, "
        "(select count(*) from meeting_action where line_id = :l) as actions, "
        "(select count(*) from plc_version v join machine m on m.id = v.machine_id where m.line_id = :l) as plc, "
        "(select count(*) from device d where d.machine_id in (select id from machine where line_id = :l)) as devices",
        l=line_id)
    return SourceCounts(machines=r.machines, production_rows=r.runs, downtime_events=r.events, incidents=r.incidents,
                        pm_tasks=r.pms, meeting_actions=r.actions, plc_versions=r.plc, devices=r.devices)


def since_days(now: datetime, days: int) -> datetime:
    return now.astimezone(timezone.utc) - timedelta(days=days)


__all__ = ["MAX_ROWS", "MainChange", "MeetingActionRow", "MilestoneRow", "OpenIncident", "ParameterEvent",
           "PlcChangeRow", "PmDue", "ProjectRow", "SourceCounts", "WaitingReview", "main_changes", "meeting_actions",
           "milestones_due", "open_incidents", "parameter_events", "plc_changes", "pm_due", "projects",
           "reviews_waiting", "since_days", "source_counts"]
