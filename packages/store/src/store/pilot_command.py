"""Pilot command center (brief 306): the rows behind Racklore staff's one page per pilot. Read-only, no table of its own.

A pilot is a ``plan`` of kind ``pilot``. Staff read across tenants, so these run in a **service session** (row-level
security is bypassed) and every query names the tenant it reads; the route that calls them is platform-admin only.

**Never a person.** Adoption is aggregated in SQL by role and by team, so no user id or name ever leaves the database.

Nothing here writes, and nothing touches a PLC, MES or CMMS: these are our own copies of the plant's records.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import one_or_none, rows
from .session import ServiceSession

MAX_STOPS = 20_000
MAX_WEEKS = 60
MAX_PAPERCUTS = 500

# A plan that is running or has finished: the two states that have a pilot to look at.
_PILOT = ("select p.id, p.tenant_id, t.name as tenant, p.plant_id, pl.name as plant, p.line_id, l.name as line, "
          "p.start_date, p.end_date, p.status from plan p join tenant t on t.id = p.tenant_id "
          "join plant pl on pl.id = p.plant_id and pl.tenant_id = p.tenant_id "
          "join line l on l.id = p.line_id and l.tenant_id = p.tenant_id "
          "where p.kind = 'pilot' and p.status in ('active', 'ended')")


@dataclass(frozen=True)
class PilotRef:
    plan_id: UUID
    tenant_id: UUID
    tenant: str
    plant_id: UUID
    plant: str
    line_id: UUID
    line: str
    start: date
    end: date
    status: str


@dataclass(frozen=True)
class DataRec:
    connections: list[tuple[str, Optional[datetime]]]      # (status, last_seen) of the line's connections
    live_sources: int                                      # collector tag feeds on the line's machines
    live_seen: Optional[datetime]
    collectors: int                                        # installed collectors of the plant's company
    heartbeat: Optional[datetime]                          # the newest collector check-in
    guard_fires: int                                       # data-quality guards that fired in the window
    last_guard_at: Optional[datetime]


@dataclass(frozen=True)
class GroupActivity:
    """One role or team: how many people, how many active. Never who."""
    name: str
    people: int
    active: int                                            # active since ``recent``
    last_at: Optional[datetime]
    since: Optional[datetime]                              # when its first person was added (roles only)


@dataclass(frozen=True)
class WorkRec:
    captures: int
    tickets_closed: int
    cmms_closed: int
    handovers_signed: int


@dataclass(frozen=True)
class BaselineRec:
    values: dict[str, Any]
    locked_by: Optional[UUID]


@dataclass(frozen=True)
class StopRec:
    ref: str
    start: datetime
    end: datetime
    machine_id: Optional[str]
    reason: Optional[str]
    planned: bool


@dataclass(frozen=True)
class CriterionRec:
    key: str
    target: float
    value: Optional[float]                                 # the latest evidence value
    met: Optional[bool]                                    # a person's call; None while unconfirmed


@dataclass(frozen=True)
class SupportRec:
    open_tickets: int
    urgent_tickets: int
    overdue_tickets: int
    requests: list[tuple[datetime, Optional[datetime], str]]   # papercuts: (raised, first reply, status)


def _ref(r: Any) -> PilotRef:
    return PilotRef(plan_id=r.id, tenant_id=r.tenant_id, tenant=r.tenant, plant_id=r.plant_id, plant=r.plant,
                    line_id=r.line_id, line=r.line, start=r.start_date, end=r.end_date, status=r.status)


def list_pilots(s: ServiceSession, *, after: Optional[UUID] = None, limit: int = 50) -> list[PilotRef]:
    where = "" if after is None else " and p.id > :after"
    return [_ref(r) for r in rows(s, f"{_PILOT}{where} order by p.id limit :n", after=after, n=limit)]


def get_pilot(s: ServiceSession, plan_id: UUID) -> Optional[PilotRef]:
    r = one_or_none(s, f"{_PILOT} and p.id = :id", id=plan_id)
    return None if r is None else _ref(r)


def data_health(s: ServiceSession, p: PilotRef, *, since: datetime) -> DataRec:
    cons = rows(s, "select status, last_seen from connection where tenant_id = :t and line_id = :l order by id limit 200",
                t=p.tenant_id, l=p.line_id)
    col = one_or_none(s, "select count(*) as n, max(last_checkin_at) as seen from fleet_collector where tenant_id = :t",
                      t=p.tenant_id)
    live = one_or_none(s, "select count(*) as n, max(v.last_seen) as seen from live_source v join machine m "
                          "on m.id = v.machine_id and m.tenant_id = v.tenant_id where v.tenant_id = :t and m.line_id = :l",
                       t=p.tenant_id, l=p.line_id)
    guard = one_or_none(s, "select count(*) as n, max(created_at) as at from notification_event "
                           "where tenant_id = :t and event_type = 'data_quality' and created_at >= :a",
                        t=p.tenant_id, a=since)
    return DataRec(connections=[(c.status, c.last_seen) for c in cons], live_sources=int(live.n),
                   live_seen=live.seen, collectors=int(col.n), heartbeat=col.seen, guard_fires=int(guard.n),
                   last_guard_at=guard.at)


# What a person did on the line, as (user_id, at). The same records brief 148 counts, plus tickets and handovers.
_MACHINES = "select id from machine where tenant_id = :t and line_id = :l"
_ACTIVITY = f"""
  select created_by as user_id, created_at as at from answer_record
   where tenant_id = :t and (line_id = :l or machine_id in ({_MACHINES}))
  union all select f.created_by, f.updated_at from answer_feedback f
    join answer_record a on a.id = f.answer_id and a.tenant_id = f.tenant_id
   where f.tenant_id = :t and (a.line_id = :l or a.machine_id in ({_MACHINES}))
  union all select opened_by, created_at from incident where tenant_id = :t and line_id = :l
  union all select e.author_id, e.ts from incident_event e
    join incident i on i.id = e.incident_id and i.tenant_id = e.tenant_id
   where e.tenant_id = :t and i.line_id = :l and e.kind <> 'ai_suggestion'
  union all select logged_by, logged_at from floor_log where tenant_id = :t and machine_id in ({_MACHINES})
  union all select e.by_user, e.at from ticket_event e join ticket k on k.id = e.ticket_id and k.tenant_id = e.tenant_id
   where e.tenant_id = :t and k.line_id = :l and e.kind <> 'system'
  union all select signed_by, signed_at from shift_handover where tenant_id = :t and line_id = :l
  union all select acknowledged_by, acknowledged_at from shift_handover where tenant_id = :t and line_id = :l
"""


def role_activity(s: ServiceSession, p: PilotRef, *, recent: datetime, until: datetime) -> list[GroupActivity]:
    """Per role on the line's member list: people, how many did anything since ``recent``, the role's latest action."""
    got = rows(s, f"""with act as (select user_id, max(at) as last_at from ({_ACTIVITY}) u
                                    where user_id is not null and at < :b group by user_id)
                      select m.role as name, count(*) as people, count(*) filter (where act.last_at >= :a) as active,
                             max(act.last_at) as last_at, min(m.created_at) as since
                        from line_member m left join act on act.user_id = m.user_id
                       where m.tenant_id = :t and m.line_id = :l and (m.until is null or m.until >= cast(:b as date))
                       group by m.role order by m.role""", t=p.tenant_id, l=p.line_id, a=recent, b=until)
    return [GroupActivity(name=r.name, people=r.people, active=r.active, last_at=r.last_at, since=r.since) for r in got]


def team_activity(s: ServiceSession, p: PilotRef, *, recent: datetime, until: datetime) -> list[GroupActivity]:
    """Per team of the plant: the same counts, over what its members did on the pilot line."""
    got = rows(s, f"""with act as (select user_id, max(at) as last_at from ({_ACTIVITY}) u
                                    where user_id is not null and at < :b group by user_id)
                      select g.name, count(*) as people, count(*) filter (where act.last_at >= :a) as active,
                             max(act.last_at) as last_at
                        from team g join team_member m on m.team_id = g.id and m.tenant_id = g.tenant_id
                        left join act on act.user_id = m.user_id
                       where g.tenant_id = :t and g.plant_id = :p
                       group by g.id, g.name, g.position order by g.position, g.name""",
               t=p.tenant_id, p=p.plant_id, l=p.line_id, a=recent, b=until)
    return [GroupActivity(name=r.name, people=r.people, active=r.active, last_at=r.last_at, since=None) for r in got]


def work(s: ServiceSession, p: PilotRef, *, since: datetime, until: datetime) -> WorkRec:
    r = one_or_none(s, f"""select
          (select count(*) from floor_log f where f.tenant_id = :t and f.machine_id in ({_MACHINES})
              and f.conflict_of is null and f.logged_at >= :a and f.logged_at < :b) as captures,
          (select count(distinct k.id) from ticket k join ticket_event e on e.ticket_id = k.id and e.tenant_id = k.tenant_id
            where k.tenant_id = :t and k.line_id = :l and k.kind = 'work_order' and k.status in ('done', 'verified')
              and e.kind = 'status' and e.text like :done and e.at >= :a and e.at < :b) as tickets_closed,
          (select count(*) from work_order w where w.tenant_id = :t and w.machine_id in ({_MACHINES})
              and w.closed_at >= :a and w.closed_at < :b) as cmms_closed,
          (select count(*) from shift_handover h where h.tenant_id = :t and h.line_id = :l
              and h.signed_at >= :a and h.signed_at < :b) as handovers""",
                    t=p.tenant_id, l=p.line_id, a=since, b=until, done="%→ Done")
    return WorkRec(captures=int(r.captures), tickets_closed=int(r.tickets_closed), cmms_closed=int(r.cmms_closed),
                   handovers_signed=int(r.handovers))


def review_weeks(s: ServiceSession, p: PilotRef, *, since: date) -> list[date]:
    """Mondays of the weeks whose review was held (a closed meeting for the line or the whole plant)."""
    got = rows(s, "select distinct week_start from review_meeting where tenant_id = :t and plant_id = :p "
                  "and status = 'closed' and week_start >= :a and ((scope_kind = 'line' and scope_ref = :l) "
                  "or scope_kind = 'plant') order by week_start limit :n",
               t=p.tenant_id, p=p.plant_id, l=str(p.line_id), a=since, n=MAX_WEEKS)
    return [r.week_start for r in got]


def baseline(s: ServiceSession, p: PilotRef) -> Optional[BaselineRec]:
    """The line's locked baseline (brief 243); without a lock, the one the pilot tracker captured (brief 107)."""
    lock = one_or_none(s, "select window_start, window_end, locked_at, locked_by from pilot_baseline_lock "
                          "where tenant_id = :t and line_id = :l", t=p.tenant_id, l=p.line_id)
    if lock is not None:
        return BaselineRec(values={"since": lock.window_start.isoformat(), "until": lock.window_end.isoformat(),
                                   "captured_at": lock.locked_at.isoformat()}, locked_by=lock.locked_by)
    r = one_or_none(s, "select baseline, created_by from pilot where tenant_id = :t and line_id = :l",
                    t=p.tenant_id, l=p.line_id)
    if r is None:
        return None
    values = r.baseline if isinstance(r.baseline, dict) else json.loads(r.baseline or "{}")
    return BaselineRec(values=values, locked_by=r.created_by)


def stops(s: ServiceSession, p: PilotRef, *, since: datetime, until: datetime) -> list[StopRec]:
    """The line's stop log (MES / PLC), planned stops included and marked."""
    got = rows(s, "select id, started_at, ended_at, machine_id, reason_code, planned from downtime_counted "
                  "where tenant_id = :t and line_id = :l and started_at >= :a and started_at < :b "
                  "order by started_at, id limit :n", t=p.tenant_id, l=p.line_id, a=since, b=until, n=MAX_STOPS)
    return [StopRec(ref=f"downtime:{r.id}", start=r.started_at, end=r.ended_at,
                    machine_id=None if r.machine_id is None else str(r.machine_id), reason=r.reason_code,
                    planned=r.planned) for r in got]


def records(s: ServiceSession, p: PilotRef, *, since: datetime, until: datetime) -> Any:
    """Both records of the pilot's line (``store.downtime``), for ``rules.downtime`` to choose from (brief 364)."""
    from . import downtime

    return downtime.line_records(s, p.line_id, since, until)


def criteria(s: ServiceSession, p: PilotRef) -> list[CriterionRec]:
    out = []
    for r in rows(s, "select criterion, target, evidence, met, confirmed_at from pilot_criteria "
                     "where tenant_id = :t and plan_id = :p order by position limit 10", t=p.tenant_id, p=p.plan_id):
        ev = r.evidence if isinstance(r.evidence, list) else json.loads(r.evidence or "[]")
        with_value = sorted((e for e in ev if e.get("value") is not None), key=lambda e: str(e.get("added_at") or ""))
        out.append(CriterionRec(key=r.criterion, target=float(r.target),
                                value=float(with_value[-1]["value"]) if with_value else None,
                                met=r.met if r.confirmed_at is not None else None))
    return out


def support(s: ServiceSession, p: PilotRef, *, today: date) -> SupportRec:
    """The plant's open tickets, and the requests its people raised to Racklore (brief 264 papercuts)."""
    t = one_or_none(s, "select count(*) as n, count(*) filter (where priority = 'urgent') as urgent, "
                       "count(*) filter (where due_on < :d) as overdue from ticket "
                       "where tenant_id = :t and plant_id = :p and status not in ('done', 'verified')",
                    t=p.tenant_id, p=p.plant_id, d=today)
    got = rows(s, "select created_at, replied_at, status from papercut where tenant_id = :t and created_at >= :a "
                  "order by created_at desc, id desc limit :n", t=p.tenant_id, a=p.start, n=MAX_PAPERCUTS)
    return SupportRec(open_tickets=int(t.n), urgent_tickets=int(t.urgent), overdue_tickets=int(t.overdue),
                      requests=[(r.created_at, r.replied_at, r.status) for r in got])


__all__ = ["BaselineRec", "CriterionRec", "DataRec", "GroupActivity", "MAX_STOPS", "PilotRef", "StopRec", "SupportRec",
           "WorkRec", "baseline", "criteria", "data_health", "get_pilot", "list_pilots", "review_weeks",
           "role_activity", "stops", "support", "team_activity", "work"]
