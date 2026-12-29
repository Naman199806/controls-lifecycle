"""My lines (brief 233): the reads behind a line card, and the weekly-summary opt-in.

``line_facts`` gathers what ``rules.my_lines.card`` reads, for any line the session can see (RLS applies). Ownership
comes from the org chart (brief 223). Nothing here writes, except the person's own opt-in row.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Optional, Sequence
from uuid import UUID

from . import changeovers, data_quality, downtime, goals, kpi_values, kpis, line_book, org as org_store, rounds, shifts
from ._sql import execute, one_or_none, rows
from .session import TenantSession

HISTORY_DAYS = 35                # this week plus the 28 days "normal" is read from
STOP_QUEUE_DAYS = 7              # as the stop reason queue (brief 211)
MAX_ROWS = 500
MAX_LINES = 50


@dataclass(frozen=True)
class LineRef:
    id: str
    name: str
    plant_id: str
    plant_name: str


@dataclass(frozen=True)
class TicketRow:
    id: str
    number: int
    title: str
    status: str
    due_on: Optional[date]
    verified_on: date            # the day it was last changed (the verify day for a verified ticket)


@dataclass(frozen=True)
class ProjectRow:
    id: str
    title: str
    status: str
    due_date: Optional[date]
    completed_on: Optional[date]
    health: Optional[str]
    health_note: str
    health_at: Optional[datetime]
    result: Any
    actual_cost: Any
    machine_ids: Any


@dataclass
class LineFacts:
    line_id: str
    name: str
    plant_id: str
    plant_name: str
    owner_id: Optional[str] = None
    owner_name: Optional[str] = None
    department: Optional[str] = None
    events: list = field(default_factory=list)
    records: Any = None                 # both downtime records (brief 357), for rules.downtime
    data_days: set = field(default_factory=set)
    ever: bool = False
    connected: bool = False
    machines: dict = field(default_factory=dict)
    first_machine: Optional[str] = None
    oee: Optional[float] = None
    oee_goal: Optional[float] = None
    stops_waiting: int = 0
    tickets: list = field(default_factory=list)
    projects: list = field(default_factory=list)
    changes: list = field(default_factory=list)
    dq: Any = None


def load_org(s: TenantSession) -> Any:
    return org_store.Org(s)


def lines(s: TenantSession, ids: Sequence[str]) -> list[LineRef]:
    """The visible lines among ``ids`` (another company's or a deleted line is simply absent)."""
    if not ids:
        return []
    got = rows(s, "select l.id, l.name, l.plant_id, p.name as plant_name from line l join plant p on p.id = l.plant_id "
                  "where l.tenant_id = :t and l.id::text = any(:i) order by l.name, l.id limit :n",
               t=s.tenant_id, i=[str(i) for i in ids], n=MAX_LINES)
    return [LineRef(str(r.id), r.name, str(r.plant_id), r.plant_name) for r in got]


def owned_line_ids(org: Any, user_id: str) -> list[str]:
    return list(dict.fromkeys(str(o.target_id) for o in org.owned_by(user_id) if o.kind == "line"))


def person(org: Any, user_id: str) -> tuple[str, Optional[str]]:
    """(name, department name)."""
    found = getattr(org, "people", {}).get(str(user_id))
    name = getattr(found, "name", None) or f"Member {str(user_id)[-4:]}"
    dept = org.department_of(str(user_id))
    return name, None if dept is None else dept.name


def tickets(s: TenantSession, line_id: str, *, since: date) -> list[TicketRow]:
    """Open tickets and recently verified ones on the line or its machines. Restricted tickets are left out."""
    got = rows(s, "select t.id, t.number, t.title, t.status, t.due_on, t.updated_at from ticket t "
                  "left join machine m on m.id = t.machine_id where not t.restricted "
                  "and coalesce(t.line_id, m.line_id) = :l and (t.status not in ('done', 'verified') or "
                  "(t.status = 'verified' and t.updated_at >= :a)) order by t.due_on nulls last, t.number limit :n",
               l=line_id, a=since, n=MAX_ROWS)
    return [TicketRow(str(r.id), r.number, r.title, r.status, r.due_on, r.updated_at.date()) for r in got]


def projects(s: TenantSession, line_id: str, *, since: date) -> list[ProjectRow]:
    got = rows(s, "select p.id, p.title, p.status, p.due_date, p.completed_on, p.result, p.actual_cost, p.machine_ids, "
                  "sp.health, sp.note, sp.created_at as health_at from project p left join lateral (select health, note, "
                  "created_at from project_status_post x where x.project_id = p.id order by created_at desc, id desc "
                  "limit 1) sp on true where p.line_id = :l and p.status <> 'dropped' and "
                  "(p.completed_on is null or p.completed_on >= :a) order by p.title, p.id limit :n",
               l=line_id, a=since, n=MAX_ROWS)
    return [ProjectRow(str(r.id), r.title, r.status, r.due_date, r.completed_on, r.health, r.note or "", r.health_at,
                       json.loads(r.result) if isinstance(r.result, str) else r.result, r.actual_cost, r.machine_ids)
            for r in got]


def stops_waiting(s: TenantSession, line_id: str, now: datetime) -> int:
    """Unplanned stops of the last 7 days with no reason at all (the stop reason queue, brief 211)."""
    r = one_or_none(s, "select count(*) as n from downtime_counted e left join machine m on m.id = e.machine_id "
                       "where coalesce(e.line_id, m.line_id) = :l and not e.planned and e.started_at >= :a "
                       "and not exists (select 1 from stop_reason r where r.stop_id = e.id)",
                    l=line_id, a=now - timedelta(days=STOP_QUEUE_DAYS))
    return int(r.n)


def line_facts(s: TenantSession, org: Any, line: LineRef, *, now: datetime) -> LineFacts:
    lid = UUID(line.id)
    start = now - timedelta(days=HISTORY_DAYS)
    monday = now.date() - timedelta(days=now.date().weekday())
    events = kpis.events_for_line(s, lid, start, now)
    records = downtime.line_records(s, lid, start, now, now=now)
    runs = kpis.runs_for_line(s, lid, start, now)
    ever = one_or_none(s, "select exists (select 1 from production_run x left join machine m on m.id = x.machine_id "
                          "where coalesce(x.line_id, m.line_id) = :l) or exists (select 1 from downtime_event x "
                          "left join machine m on m.id = x.machine_id where coalesce(x.line_id, m.line_id) = :l) as ok",
                       l=lid)
    machines = rows(s, "select id, name from machine where line_id = :l order by name, id limit :n", l=lid, n=MAX_ROWS)
    inputs = data_quality.line_inputs(s, lid, now - timedelta(hours=24), now + timedelta(minutes=10))
    values = kpi_values.latest(s, kpi_key="oee", owners=[("line", line.id)])
    goal = next((g for g in sorted(goals.SqlRepo(s).goals(), key=lambda g: g.due, reverse=True)
                 if g.kpi_key == "oee" and g.owner_kind == "line" and str(g.owner_id) == line.id
                 and g.status != "proposed" and g.start_on <= now.date() <= g.due), None)
    owners = [str(u) for u in org.owners_of("line", line.id)]
    owner = owners[0] if owners else None
    name, dept = person(org, owner) if owner else (None, None)
    waiting = line_book.list_changes(s, UUID(line.plant_id), status="in_review", line_id=lid, waiting_for_me=True)
    return LineFacts(
        line_id=line.id, name=line.name, plant_id=line.plant_id, plant_name=line.plant_name, owner_id=owner,
        owner_name=name, department=dept, events=events, records=records,
        data_days=({x.started_at.date() for x in (*events, *runs)} | {o.opened_at.date() for o in records.orders}),
        ever=bool(ever.ok) or bool(records.orders),
        connected=bool(inputs.connection_ids), machines={str(m.id): m.name for m in machines},
        first_machine=str(machines[0].id) if machines else None,
        oee=values[0].value if values else None, oee_goal=None if goal is None else float(goal.target),
        stops_waiting=stops_waiting(s, line.id, now),
        tickets=tickets(s, line.id, since=monday), projects=projects(s, line.id, since=monday),
        changes=[{"id": c["id"], "ref": c["ref"], "title": c["title"]} for c in waiting], dq=inputs)


# ---- the Owner tab ---------------------------------------------------------------------------------------------------

def people(org: Any, line_id: str) -> list[dict[str, Any]]:
    """Solid: who owns the line and the people below them. Dotted: positions with a dotted line to it (223)."""
    owners = [str(u) for u in org.owners_of("line", line_id)]
    seen: dict[str, str] = {u: "owner" for u in owners}
    for u in owners:
        for below in org.subtree(u):
            seen.setdefault(str(below), "solid")
    by_id = {p.id: p for p in org.positions}
    for d in org.dotted:
        if d.target_kind == "line" and str(d.target_id) == line_id:
            p = by_id.get(d.position_id)
            if p is not None and p.person_id:
                seen.setdefault(str(p.person_id), "dotted")
    titles = {str(p.person_id): p.title for p in org.positions if p.person_id}
    out = []
    for u, tie in seen.items():
        name, dept = person(org, u)
        out.append({"user_id": u, "name": name, "title": titles.get(u, ""), "department": dept, "tie": tie})
    order = {"owner": 0, "solid": 1, "dotted": 2}
    return sorted(out, key=lambda x: (order[x["tie"]], x["name"].lower()))


def handover(s: TenantSession, line_id: str, *, now: datetime) -> dict[str, Any]:
    """The latest shift report's lead notes, and incident handover notes of the last 24 hours."""
    lid = UUID(line_id)
    reports = shifts.list_reports(s, lid, limit=1).items
    r = reports[0] if reports else None
    notes = shifts.handover_notes(s, lid, now - timedelta(hours=24), now)
    return {"report": None if r is None else {"id": str(r.id), "shift_name": r.shift_name, "shift_day": r.shift_day,
                                             "lead_notes": r.lead_notes, "signed_name": r.signed_name},
            "notes": [{"at": n.ts, "incident": n.incident_title, "text": n.text, "from_name": n.from_name}
                      for n in notes]}


def week_activity(s: TenantSession, line: LineRef, *, now: datetime) -> dict[str, int]:
    """Changeovers run (216) and operator rounds missed or late (218) in the last 7 days."""
    lid = UUID(line.id)
    runs = changeovers.runs(s, lid, now - timedelta(days=7))
    done = rounds.compliance(s, UUID(line.plant_id), line_id=lid, days=7, now=now)
    return {"changeovers": len(runs), "rounds_late": sum(t["totals"]["late"] for t in done["teams"]),
            "rounds_skipped": sum(t["totals"]["skipped"] for t in done["teams"])}


# ---- weekly summary opt-in ------------------------------------------------------------------------------------------

def summary_on(s: TenantSession) -> bool:
    r = one_or_none(s, "select enabled from owner_summary_optin where tenant_id = :t and user_id = :u",
                    t=s.tenant_id, u=s.user_id)
    return bool(r and r.enabled)


def set_summary(s: TenantSession, on: bool) -> None:
    execute(s, "insert into owner_summary_optin (tenant_id, user_id, enabled) values (:t, :u, :on) "
               "on conflict (tenant_id, user_id) do update set enabled = :on, updated_at = now()",
            t=s.tenant_id, u=s.user_id, on=on)


def summary_users(s: Any, tenant_id: UUID | str) -> list[UUID]:
    """Worker (service session): who opted in, one tenant."""
    return [r.user_id for r in rows(s, "select user_id from owner_summary_optin where tenant_id = :t and enabled "
                                       "order by user_id", t=tenant_id)]
