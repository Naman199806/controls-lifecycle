"""Contribution record (brief 229): the company switch, the two notes, the access log, and the facts about one person.

The facts are read with plain queries in a tenant session and handed to ``rules.contribution``. Restricted tickets are
left out for everyone (as in the roll-ups), so the person, their manager and an admin read the same rows. Nothing about
sign-ins, hours or clicks is read. Nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional
from uuid import UUID

from . import data_quality, department_work, goals, kpi_values, kpis, permissions
from ._sql import execute, one_or_none, rows
from .session import TenantSession

MAX_ROWS = 2000
TARGET = "contribution_person"
_CLOSED_ON = ("case when t.status in ('done', 'verified') then coalesce((select max(e.at) from ticket_event e "
              "where e.ticket_id = t.id and e.kind = 'status' and e.text like '%Done'), t.updated_at)::date end")
_MINE = ("(t.owner_id = :u or exists (select 1 from ticket_assignee a where a.ticket_id = t.id "
         "and a.user_id = :u))")


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


# ---- switch and notes ---------------------------------------------------------------------------------------

def get_mode(s: TenantSession) -> str:
    r = one_or_none(s, "select mode from contribution_setting where tenant_id = :t", t=s.tenant_id)
    return r.mode if r else "off"


def set_mode(s: TenantSession, mode: str) -> str:
    permissions.require_admin(s, "turn the contribution record on or off")
    execute(s, "insert into contribution_setting (tenant_id, mode, updated_by) values (:t, :m, :u) "
               "on conflict (tenant_id) do update set mode = :m, updated_by = :u, updated_at = now()",
            t=s.tenant_id, m=mode, u=s.user_id)
    return mode


def is_admin(s: TenantSession) -> bool:
    return permissions.context(s).tenant_admin


def notes(s: TenantSession, person_id: UUID, period: str) -> dict[str, dict[str, Any]]:
    got = rows(s, "select side, note, author_name, updated_at from contribution_note "
                  "where person_id = :p and period = :q", p=person_id, q=period)
    return {r.side: {"text": r.note, "author": r.author_name, "updated_at": r.updated_at} for r in got if r.note}


def save_note(s: TenantSession, person_id: UUID, period: str, side: str, note: str, author_name: str) -> None:
    execute(s, "insert into contribution_note (tenant_id, person_id, period, side, note, author_id, author_name) "
               "values (:t, :p, :q, :s, :n, :u, :a) on conflict (tenant_id, person_id, period, side) "
               "do update set note = :n, author_id = :u, author_name = :a, updated_at = now()",
            t=s.tenant_id, p=person_id, q=period, s=side, n=note, u=s.user_id, a=author_name[:120] or "Member")


def access_log(s: TenantSession, person_id: UUID, limit: int = 100) -> list[Any]:
    """Who viewed or exported this person's record, newest first."""
    return rows(s, "select user_id, action, at, detail from audit_log where target_table = :tt and target_id = :i "
                   "and starts_with(action, 'contribution.') order by at desc limit :n",
                tt=TARGET, i=str(person_id), n=limit)


# ---- facts --------------------------------------------------------------------------------------------------

def _projects(s: TenantSession, person: UUID) -> list[SimpleNamespace]:
    got = rows(s, "select p.id, p.title, p.status, p.completed_on, p.result, p.owner_id = :u as led from project p "
                  "where p.status <> 'dropped' and (p.owner_id = :u or exists (select 1 from ticket t where "
                  f"t.project_id = p.id and not t.restricted and {_MINE})) order by p.id limit :n",
               u=person, n=MAX_ROWS)
    out = []
    for r in got:
        result = _json(r.result)
        proved = department_work.verified_outcome(r.status, result)
        downtime = (result or {}).get("downtime") or {}
        ok = proved["state"] == "verified"
        out.append(SimpleNamespace(
            id=str(r.id), title=r.title, status=r.status, completed_on=r.completed_on, led=bool(r.led),
            minutes_per_month=proved["minutes_per_month"], savings_per_month=proved["savings_per_month"],
            repeat_before=int(downtime.get("repeat_stops_before") or 0) if ok else 0,
            repeat_after=int(downtime.get("repeat_stops_after") or 0) if ok else 0))
    return out


def _tickets(s: TenantSession, person: UUID) -> list[SimpleNamespace]:
    got = rows(s, f"select t.id, t.number, t.title, t.kind, t.status, t.labels, t.due_on, t.close_reason, t.line_id, "
                  f"{_CLOSED_ON} as closed_on from ticket t where not t.restricted and {_MINE} "
                  "order by t.created_at desc limit :n", u=person, n=MAX_ROWS)
    return [SimpleNamespace(id=str(r.id), number=r.number, title=r.title, kind=r.kind, status=r.status,
                            labels=list(r.labels or []), due_on=r.due_on, close_reason=r.close_reason,
                            line_id=str(r.line_id) if r.line_id else None, closed_on=r.closed_on) for r in got]


def _department_requests(s: TenantSession, person: UUID) -> tuple[list, list, list]:
    """(ideas that became projects, engineering changes, PPAP items)."""
    base = (f"select w.ticket_id, w.kind_key, w.details, w.created_at, t.title, t.updated_at, {_CLOSED_ON} as closed_on "
            "from department_work w "
            "join ticket t on t.id = w.ticket_id where not t.restricted and ")
    authored = rows(s, base + "w.author_id = :u and (w.kind_key = 'eng_change' or (w.kind_key = 'ci_idea' "
                              "and w.project_id is not null)) limit :n", u=person, n=MAX_ROWS)
    ideas = [SimpleNamespace(ticket_id=str(r.ticket_id), title=r.title, on=r.created_at.date())
             for r in authored if r.kind_key == "ci_idea"]
    changes = [SimpleNamespace(href=f"/tickets/{r.ticket_id}", title=r.title, role="raised", on=r.created_at.date())
               for r in authored if r.kind_key == "eng_change"]
    for r in rows(s, "select id, line_id, ref, title, created_at, verified_at, requested_by = :u as raised, "
                     "verified_by = :u as checked from moc_request where (requested_by = :u or verified_by = :u) "
                     "and status <> 'draft' order by created_at desc limit :n", u=person, n=MAX_ROWS):
        when = r.created_at if r.raised else (r.verified_at or r.created_at)
        changes.append(SimpleNamespace(href=f"/lines/{r.line_id}/changes/{r.id}", title=f"{r.ref} {r.title}",
                                       role="raised" if r.raised else "checked", on=when.date()))
    # a finished item belongs to the day it was finished: a later comment or edit must not move it to another quarter
    ppap = [SimpleNamespace(ticket_id=str(r.ticket_id), title=r.title, on=r.closed_on or r.updated_at.date(),
                            status=str((_json(r.details) or {}).get("status") or "not_started"))
            for r in rows(s, base + f"w.kind_key = 'ppap_item' and {_MINE} limit :n", u=person, n=MAX_ROWS)]
    return ideas, changes, ppap


def _fixes(s: TenantSession, person: UUID) -> list[SimpleNamespace]:
    got = rows(s, "select j.incident_id, i.title, j.confirmed_at from job_summary j join incident i "
                  "on i.id = j.incident_id where j.status = 'confirmed' and j.confirmed_by = :u "
                  "order by j.confirmed_at desc limit :n", u=person, n=MAX_ROWS)
    return [SimpleNamespace(incident_id=str(r.incident_id), title=r.title, on=r.confirmed_at.date()) for r in got]


def _crew(s: TenantSession, person: UUID) -> list[SimpleNamespace]:
    """Confirmed skill levels of everyone on the lines this person is on the skills matrix of."""
    got = rows(s, "select sp.line_id, l.name as line, sk.key, sk.name as skill, sp.id as person_key, sp.shift, "
                  "coalesce(sp.user_id = :u, false) as mine, ps.level, "
                  "case when ps.confirmed_by is not null then ps.confirmed_at::date end as confirmed_on "
                  "from skill_person sp join person_skill ps on ps.person_id = sp.id "
                  "join skill sk on sk.id = ps.skill_id join line l on l.id = sp.line_id "
                  "where sp.active and sp.line_id in (select line_id from skill_person where user_id = :u and active) "
                  "order by l.name, sk.name limit :n", u=person, n=MAX_ROWS * 5)
    return [SimpleNamespace(line_id=str(r.line_id), line=r.line, skill_key=r.key, skill=r.skill,
                            person_key=str(r.person_key), shift=r.shift, mine=r.mine, level=r.level,
                            confirmed_on=r.confirmed_on) for r in got]


def _goal_value(s: TenantSession, g: Any, repo: Any) -> Optional[float]:
    """The number the goal is judged by at its due date: the KPI's own value, else the last check-in's."""
    if g.kpi_key:
        kind, owner = g.owner_kind, g.owner_id
        have = [v for v in kpi_values.kpi_series(s, g.kpi_key, kind, owner, weeks=104)
                if v.value is not None and g.start_on <= v.period_start + timedelta(days=6)
                and v.period_start <= g.due]
        if have:
            return float(have[-1].value)
    elif g.project_id:
        progress = repo.project_progress(g.project_id)
        if progress is not None:
            return float(progress)
    for c in repo.checkins(g.id):
        if c.value is not None and c.period_start <= g.due:
            return float(c.value)
    return None


def _goals(s: TenantSession, person: UUID) -> list[SimpleNamespace]:
    repo = goals.SqlRepo(s)
    out = []
    for g in repo.goals():
        if g.person_id != person:
            continue
        out.append(SimpleNamespace(
            id=str(g.id), title=g.title, due=g.due, start_on=g.start_on, cadence=g.cadence, agreement=g.agreement,
            direction=g.direction, target=g.target, value=_goal_value(s, g, repo),
            checkins=[c.period_start for c in repo.checkins(g.id)]))
    return out


def lines(s: TenantSession) -> dict[str, SimpleNamespace]:
    return {str(r.id): SimpleNamespace(name=r.name, plant_id=str(r.plant_id))
            for r in rows(s, "select id, name, plant_id from line order by name limit :n", n=MAX_ROWS)}


def production(s: TenantSession, start: date, end: date) -> tuple[list[Any], list[Any]]:
    """(runs, stops) from ``start`` up to and including ``end``. Loaded once and shared across a team export."""
    a = datetime.combine(start, time.min, tzinfo=timezone.utc)
    b = datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc)
    return kpis.runs_between(s, a, b), kpis.events_between(s, a, b)


def line_quality(s: TenantSession, line_id: str, end: date, now: datetime) -> Optional[SimpleNamespace]:
    """The last 7 days of the period (up to now) for the data-trust check."""
    stop = min(now, datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc))
    start = stop - timedelta(days=7)
    if one_or_none(s, "select 1 from connection where line_id = :l and status = 'on' limit 1", l=UUID(line_id)) is None:
        return None
    return SimpleNamespace(inputs=data_quality.line_inputs(s, UUID(line_id), start, stop), start=start, end=stop,
                           now=now)


def facts(s: TenantSession, person_id: UUID) -> dict[str, Any]:
    """Everything that is about this one person (not the plant's production rows)."""
    ideas, changes, ppap = _department_requests(s, person_id)
    return {"projects": _projects(s, person_id), "tickets": _tickets(s, person_id), "ideas": ideas,
            "eng_changes": changes, "ppap": ppap, "fixes": _fixes(s, person_id), "crew": _crew(s, person_id),
            "goals": _goals(s, person_id)}


__all__ = ["TARGET", "access_log", "facts", "get_mode", "is_admin", "line_quality", "lines", "notes", "production",
           "save_note", "set_mode"]
