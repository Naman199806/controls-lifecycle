"""Manager views (brief 226): 1:1 notes, the weekly-note opt-in, and the reads ``rules.my_team`` works from.

The org (223), goals (225) and KPI values (224) are reached only through the names in ``docs/org-contract.md``, and
imported when used: until those briefs merge, ``Readers`` raises ``NotReady`` (no org) or answers with nothing (no
goals, no KPIs). Projects and tickets are read here. Every call runs in a tenant session, so RLS applies.
"""
from __future__ import annotations

import importlib
import inspect
import json
from dataclasses import dataclass
from datetime import date, datetime
from types import SimpleNamespace
from typing import Any, Callable, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreInvalidTransition
from .session import TenantSession

MAX_NOTES = 8000
MAX_ROWS = 5000


class NotReady(Exception):
    """The org chart (brief 223) is not installed."""


@dataclass(frozen=True)
class OneOnOne:
    leader_id: str
    report_id: str
    notes: str = ""
    updated_at: Optional[datetime] = None
    last_met_at: Optional[datetime] = None


@dataclass(frozen=True)
class ProjectFact:
    id: str
    title: str
    line_id: str
    line_name: str
    plant_id: str
    owner_id: str
    status: str
    start_date: Optional[date]
    due_date: Optional[date]
    completed_on: Optional[date]
    health: Optional[str]
    health_note: str
    health_at: Optional[datetime]
    minutes_per_day: Optional[float]
    value_per_year: Optional[float]
    result_label: Optional[str]


@dataclass(frozen=True)
class TicketFact:
    id: str
    number: int
    title: str
    owner_id: str
    assignee_ids: list[str]
    line_id: Optional[str]
    status: str
    due_on: Optional[date]
    wait_reason: Optional[str]
    updated_at: datetime


# ---- 1:1 notes and opt-in ------------------------------------------------------------------------------------------

def _note(r: Any) -> OneOnOne:
    return OneOnOne(str(r.leader_id), str(r.report_id), r.notes, r.updated_at, r.last_met_at)


_NOTE_COLS = "leader_id, report_id, notes, updated_at, last_met_at"


def get_one_on_one(s: TenantSession, leader: str, report: str) -> OneOnOne:
    r = one_or_none(s, f"select {_NOTE_COLS} from one_on_one where tenant_id = :t and leader_id = :l and report_id = :r",
                    t=s.tenant_id, l=leader, r=report)
    return _note(r) if r else OneOnOne(leader, report)


def notes_about_me(s: TenantSession) -> list[OneOnOne]:
    return [_note(r) for r in rows(s, f"select {_NOTE_COLS} from one_on_one where tenant_id = :t and report_id = :u "
                                      "order by leader_id limit 20", t=s.tenant_id, u=s.user_id)]


def save_notes(s: TenantSession, leader: str, report: str, notes: str, seen: Optional[datetime]) -> OneOnOne:
    """Both people edit one field, so a save names the version it started from and never overwrites a newer one."""
    if len(notes) > MAX_NOTES:
        raise StoreInvalidInput(f"Notes can be at most {MAX_NOTES} characters", details={"field": "notes"})
    now = one_or_none(s, "select updated_at from one_on_one where tenant_id = :t and leader_id = :l and report_id = :r "
                         "for update", t=s.tenant_id, l=leader, r=report)
    if now is not None and now.updated_at != seen:
        raise StoreInvalidTransition("These notes changed while you were writing. Reload, then add yours.")
    execute(s, "insert into one_on_one (tenant_id, leader_id, report_id, notes, notes_by) values (:t, :l, :r, :n, :u) "
               "on conflict (tenant_id, leader_id, report_id) do update set notes = :n, notes_by = :u, updated_at = now()",
            t=s.tenant_id, l=leader, r=report, n=notes, u=s.user_id)
    return get_one_on_one(s, leader, report)


def mark_met(s: TenantSession, leader: str, report: str) -> OneOnOne:
    execute(s, "insert into one_on_one (tenant_id, leader_id, report_id, last_met_at) values (:t, :l, :r, now()) "
               "on conflict (tenant_id, leader_id, report_id) do update set last_met_at = now()",
            t=s.tenant_id, l=leader, r=report)
    return get_one_on_one(s, leader, report)


def weekly_note_on(s: TenantSession) -> bool:
    r = one_or_none(s, "select enabled from weekly_note_optin where tenant_id = :t and user_id = :u",
                    t=s.tenant_id, u=s.user_id)
    return bool(r and r.enabled)


def set_weekly_note(s: TenantSession, on: bool) -> None:
    execute(s, "insert into weekly_note_optin (tenant_id, user_id, enabled) values (:t, :u, :on) "
               "on conflict (tenant_id, user_id) do update set enabled = :on, updated_at = now()",
            t=s.tenant_id, u=s.user_id, on=on)


def weekly_note_users(s: Any, tenant_id: UUID | str) -> list[UUID]:
    """Worker (service session): who opted in, one tenant."""
    return [r.user_id for r in rows(s, "select user_id from weekly_note_optin where tenant_id = :t and enabled "
                                       "order by user_id", t=tenant_id)]


# ---- projects and tickets ------------------------------------------------------------------------------------------

def projects_of(s: TenantSession, user_ids: Sequence[str],
                result_facts: Callable[[Any, Any, Any], tuple]) -> list[ProjectFact]:
    if not user_ids:
        return []
    got = rows(s, "select p.id, p.title, p.line_id, l.name as line_name, l.plant_id, p.owner_id, p.status, "
                  "p.start_date, p.due_date, p.completed_on, p.result, p.actual_cost, p.machine_ids, "
                  "sp.health, sp.note, sp.created_at as health_at from project p join line l on l.id = p.line_id "
                  "left join lateral (select health, note, created_at from project_status_post x "
                  "where x.project_id = p.id order by created_at desc, id desc limit 1) sp on true "
                  "where p.owner_id = any(cast(:u as uuid[])) and p.status <> 'dropped' order by p.id limit :n",
               u=list(user_ids), n=MAX_ROWS)
    out = []
    for r in got:
        result = json.loads(r.result) if isinstance(r.result, str) else r.result
        label = minutes = value = None
        if result:
            from . import projects
            cost = projects.line_downtime_cost(s, r.line_id, r.machine_ids)
            label, minutes, value = result_facts(result, r.actual_cost, cost)
        out.append(ProjectFact(str(r.id), r.title, str(r.line_id), r.line_name, str(r.plant_id), str(r.owner_id),
                               r.status, r.start_date, r.due_date, r.completed_on, r.health, r.note or "", r.health_at,
                               minutes, value, label))
    return out


def tickets_of(s: TenantSession, user_ids: Sequence[str]) -> list[TicketFact]:
    """Tickets these people own or are assigned to. Restricted tickets are left out, as in the roll-up (219)."""
    if not user_ids:
        return []
    got = rows(s, "select t.id, t.number, t.title, t.owner_id, t.line_id, t.status, t.due_on, t.wait_reason, "
                  "t.updated_at, array(select a.user_id from ticket_assignee a where a.ticket_id = t.id) as assignees "
                  "from ticket t where not t.restricted and (t.owner_id = any(cast(:u as uuid[])) or exists "
                  "(select 1 from ticket_assignee a where a.ticket_id = t.id and a.user_id = any(cast(:u as uuid[])))) "
                  "order by t.updated_at desc limit :n", u=list(user_ids), n=MAX_ROWS)
    return [TicketFact(str(r.id), r.number, r.title, str(r.owner_id), [str(a) for a in r.assignees],
                       str(r.line_id) if r.line_id else None, r.status, r.due_on, r.wait_reason, r.updated_at)
            for r in got]


# ---- the reader ----------------------------------------------------------------------------------------------------

def _module(name: str) -> Any:
    try:
        return importlib.import_module(f"store.{name}")
    except ModuleNotFoundError as e:
        if e.name != f"store.{name}":
            raise
        return None


class Readers:
    """What ``rules.my_team`` asks for, over the contract names. A function that takes a session is given this one.

    Beyond the contract, ``org`` may offer ``departments()``, ``position_of(user)``, ``dotted_into(user)`` and
    ``name_of(user)``. Without them: departments come from ``department_of``, levels are unknown, no dotted-line
    slice is shown (closed, never open) and names come from team membership.
    """

    def __init__(self, s: TenantSession, *, kpi_def: Callable[[str], Any], result_facts: Callable[..., tuple],
                 org: Any = None, goals: Any = None, kpis: Any = None):
        self.s = s
        org = org or _module("org")
        if org is None:
            raise NotReady()
        # brief 223's ``Org(s)`` answers the contract without a session and loads the chart once per request
        self.org = org.Org(s) if hasattr(org, "Org") else org
        self.goals = goals or _module("goals")
        self.kpis = kpis or _module("kpi_values")
        self.kpi_def = kpi_def
        self._result_facts = result_facts
        self._names: Optional[dict[str, str]] = None

    def _call(self, module: Any, name: str, *args: Any, default: Any = None, **kw: Any) -> Any:
        fn = getattr(module, name, None)
        if fn is None:
            return default
        first = next(iter(inspect.signature(fn).parameters), "")
        return fn(self.s, *args, **kw) if first in ("s", "session") else fn(*args, **kw)

    @staticmethod
    def _uid(v: str) -> Any:
        try:
            return UUID(v)
        except ValueError:                      # the in-memory fake uses plain ids
            return v

    # org
    def subtree(self, user_id: str, direct_only: bool = False) -> list:
        return list(self._call(self.org, "subtree", self._uid(user_id), direct_only=direct_only, default=[]))

    def department_of(self, user_id: str) -> Any:
        return self._call(self.org, "department_of", self._uid(user_id))

    def manager_of(self, user_id: str) -> Any:
        return self._call(self.org, "manager_of", self._uid(user_id))

    def position_of(self, user_id: str) -> Any:
        return self._call(self.org, "position_of", self._uid(user_id))

    def dotted_into(self, user_id: str) -> list:
        """(person, dotted line) pairs on things this person owns: from ``dotted_into``, else 223's ``slices``."""
        got = self._call(self.org, "dotted_into", self._uid(user_id))
        if got is not None:
            return list(got)
        slices = getattr(self.org, "slices", None)
        if slices is None:
            return []
        people = [str(p.person_id) for p in getattr(self.org, "positions", []) if p.person_id]
        return [(person, SimpleNamespace(target_kind=kind, target_id=target))
                for person in people if person != user_id for kind, target in slices(user_id, person)]

    def departments(self) -> list:
        listed = getattr(self.org, "departments", None)
        if listed is not None:
            return list(self._call(self.org, "departments") if callable(listed) else listed)
        found = {str(d.id): d for u in self.members() if (d := self.department_of(u)) is not None}
        return list(found.values())

    def members(self) -> list[str]:
        seated = [str(p.person_id) for p in getattr(self.org, "positions", []) if p.person_id]
        return list(dict.fromkeys(seated + [str(r.user_id) for r in rows(
            self.s, "select user_id from tenant_member where tenant_id = :t order by user_id limit :n",
            t=self.s.tenant_id, n=MAX_ROWS)]))

    def name_of(self, user_id: str) -> str:
        person = getattr(self.org, "people", {}).get(user_id)
        got = getattr(person, "name", None) or self._call(self.org, "name_of", self._uid(user_id))
        if got:
            return got
        if self._names is None:
            self._names = {str(r.user_id): r.user_name for r in rows(
                self.s, "select user_id, user_name from team_member where tenant_id = :t", t=self.s.tenant_id)}
        return self._names.get(user_id) or f"Member {user_id[-4:]}"

    def is_company_viewer(self, user_id: str) -> bool:
        """Admins and the operations role see everything (223). Only ever asked about the session's own user."""
        if getattr(self.org, "sees_all", None) is not None:
            return bool(self.org.sees_all(user_id))
        if user_id != str(self.s.user_id):
            return False
        from . import permissions, rollup
        return permissions.context(self.s).tenant_admin or rollup.is_operations(self.s)

    # goals and KPIs
    def goals_for(self, user_id: str) -> list:
        return list(self._call(self.goals, "goals_for", self._uid(user_id), default=[]))

    def department_goals(self, department_id: str, viewer: str) -> list:
        got = self._call(self.goals, "goals_under", self._uid(viewer), default=[])
        return [g for g in got if g.owner_kind == "department" and str(g.owner_id) == department_id]

    def checkins(self, goal_id: Any) -> list:
        return list(self._call(self.goals, "checkins", goal_id, default=[]))

    def kpis_for(self, user_id: str) -> list:
        fn = getattr(self.kpis, "kpis_for", None)
        extra = {"org": self.org} if fn and "org" in inspect.signature(fn).parameters else {}
        return list(self._call(self.kpis, "kpis_for", self._uid(user_id), default=[], **extra))

    def kpi_series(self, kpi_key: str, owner_kind: str, owner_id: Any, weeks: int = 4) -> list:
        return list(self._call(self.kpis, "kpi_series", kpi_key, owner_kind, owner_id, weeks=weeks, default=[]))

    # work
    def projects_of(self, user_ids: Sequence[str]) -> list[ProjectFact]:
        return projects_of(self.s, user_ids, self._result_facts)

    def tickets_of(self, user_ids: Sequence[str]) -> list[TicketFact]:
        return tickets_of(self.s, user_ids)


__all__ = ["NotReady", "OneOnOne", "ProjectFact", "Readers", "TicketFact", "get_one_on_one", "mark_met",
           "notes_about_me", "projects_of", "save_notes", "set_weekly_note", "tickets_of", "weekly_note_on",
           "weekly_note_users"]
