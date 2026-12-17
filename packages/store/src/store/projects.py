"""Engineering projects repository (brief 124): projects per line with milestones, links and updates.

A project is one piece of work on a line (a fixture change, a retrofit). It links to improvement proposals (brief 78),
roadmap scenarios (brief 99) and workspace items (brief 121) by id only: the title is read live from the target, never
copied. When a project is marked done, the caller computes the KPI result with ``rules.project_impact`` and saves it
here with ``save_result``; this module never computes KPIs or money. Nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

KINDS = ("quick_fix", "improvement", "retrofit", "capex", "npi")
STATUSES = ("idea", "planned", "in_progress", "done", "dropped")
KPIS = ("oee", "availability", "performance", "quality")
LINK_KINDS = ("improvement_proposal", "roadmap_scenario", "workspace_item")
UPDATE_KINDS = ("note", "status", "result", "summary", "next_steps")
MAX_MACHINES = 50
MAX_MILESTONES = 200
MAX_LINKS = 100
MAX_UPDATES = 500

UNSET: Any = object()
_LINK_TITLE = {"improvement_proposal": ("improvement_proposal", "title"),
               "roadmap_scenario": ("roadmap_scenario", "name"),
               "workspace_item": ("workspace_item", "title")}


@dataclass(frozen=True)
class Project:
    id: UUID
    line_id: UUID
    line_name: str
    title: str
    description: str
    kind: str
    owner_name: str
    owner_id: Optional[UUID]
    sponsor: Optional[str]
    status: str
    start_date: Optional[date]
    due_date: Optional[date]
    budget: Optional[Decimal]
    actual_cost: Optional[Decimal]
    kpi: str
    kpi_baseline: Optional[Decimal]
    kpi_target: Optional[Decimal]
    machine_ids: list[UUID]
    completed_on: Optional[date]
    result: Optional[dict[str, Any]]
    result_version: Optional[str]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Link:
    id: UUID
    project_id: UUID
    kind: str
    ref_id: UUID
    title: Optional[str]            # read live from the target; None when it is gone or not visible
    created_at: datetime


@dataclass(frozen=True)
class Milestone:
    id: UUID
    project_id: UUID
    title: str
    due_date: date
    done_on: Optional[date]
    created_at: datetime


@dataclass(frozen=True)
class Update:
    id: UUID
    project_id: UUID
    kind: str
    body: str
    ai_drafted: bool
    ai_model: Optional[str]
    author_id: Optional[UUID]
    created_at: datetime


@dataclass(frozen=True)
class Totals:
    by_status: dict[str, int] = field(default_factory=dict)
    budget: Decimal = Decimal(0)
    actual_cost: Decimal = Decimal(0)
    count: int = 0


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _text(name: str, v: Optional[str], lo: int, hi: int) -> str:
    v = (v or "").strip()
    if not lo <= len(v) <= hi:
        raise _bad(name, f"{name} must be {lo} to {hi} characters" if lo else f"{name} must be at most {hi} characters")
    return v


def _money(name: str, v: Any) -> Optional[Decimal]:
    if v is None:
        return None
    d = Decimal(str(v))
    if not d.is_finite() or d < 0 or d >= Decimal("1e12"):
        raise _bad(name, f"{name} must be 0 or more")
    return d


def _pct(name: str, v: Any) -> Optional[Decimal]:
    if v is None:
        return None
    d = Decimal(str(v))
    if not d.is_finite() or d < 0 or d > 200:
        raise _bad(name, f"{name} must be a percentage from 0 to 200")
    return d


def _choice(name: str, v: str, allowed: Sequence[str]) -> str:
    if v not in allowed:
        raise _bad(name, f"{name} must be one of {list(allowed)}", allowed=list(allowed))
    return v


def _dates(start: Optional[date], due: Optional[date]) -> None:
    if start is not None and due is not None and due < start:
        raise _bad("due_date", "due date is before the start date")


def _json(v: Any) -> Any:
    if v is None or isinstance(v, (dict, list)):
        return v
    return json.loads(v)


_COLS = ("p.id, p.line_id, l.name as line_name, p.title, p.description, p.kind, p.owner_name, p.owner_id, p.sponsor, "
         "p.status, p.start_date, p.due_date, p.budget, p.actual_cost, p.kpi, p.kpi_baseline, p.kpi_target, "
         "p.machine_ids, p.completed_on, p.result, p.result_version, p.created_at, p.updated_at")
_FROM = "from project p join line l on l.id = p.line_id"


def _project(r: Any) -> Project:
    return Project(
        id=r.id, line_id=r.line_id, line_name=r.line_name, title=r.title, description=r.description, kind=r.kind,
        owner_name=r.owner_name, owner_id=r.owner_id, sponsor=r.sponsor, status=r.status, start_date=r.start_date,
        due_date=r.due_date, budget=r.budget, actual_cost=r.actual_cost, kpi=r.kpi, kpi_baseline=r.kpi_baseline,
        kpi_target=r.kpi_target, machine_ids=list(r.machine_ids or []), completed_on=r.completed_on,
        result=_json(r.result), result_version=r.result_version, created_at=r.created_at, updated_at=r.updated_at)


def _check_machines(s: TenantSession, line_id: UUID, machine_ids: Sequence[UUID]) -> list[UUID]:
    ids = list(dict.fromkeys(machine_ids))
    if len(ids) > MAX_MACHINES:
        raise _bad("machine_ids", f"at most {MAX_MACHINES} machines per project")
    if ids:
        n = one_or_none(s, "select count(*) as n from machine where id = any(:ids) and line_id = :l",
                        ids=ids, l=line_id).n
        if n != len(ids):
            raise _bad("machine_ids", "every machine must be on the project's line")
    return ids


# ---- projects -----------------------------------------------------------------------------------

def get(s: TenantSession, project_id: UUID) -> Project:
    r = one_or_none(s, f"select {_COLS} {_FROM} where p.id = :id", id=project_id)
    if r is None:
        raise StoreNotFound(f"project {project_id} not found", details={"table": "project", "id": str(project_id)})
    return _project(r)


def create(s: TenantSession, line_id: UUID, *, title: str, kind: str, owner_name: str, description: str = "",
           owner_id: Optional[UUID] = None, sponsor: Optional[str] = None, status: str = "idea",
           start_date: Optional[date] = None, due_date: Optional[date] = None, budget: Any = None,
           actual_cost: Any = None, kpi: str = "oee", kpi_baseline: Any = None, kpi_target: Any = None,
           machine_ids: Sequence[UUID] = ()) -> Project:
    title = _text("title", title, 1, 200)
    owner_name = _text("owner_name", owner_name, 1, 120)
    description = _text("description", description, 0, 4000)
    sponsor = (_text("sponsor", sponsor, 0, 120) or None) if sponsor is not None else None
    _choice("kind", kind, KINDS)
    _choice("kpi", kpi, KPIS)
    if _choice("status", status, STATUSES) == "done":
        raise _bad("status", "mark a project done with set_status so the result check can run")
    _dates(start_date, due_date)
    budget, actual_cost = _money("budget", budget), _money("actual_cost", actual_cost)
    kpi_baseline, kpi_target = _pct("kpi_baseline", kpi_baseline), _pct("kpi_target", kpi_target)
    require_visible(s, "line", line_id)
    ids = _check_machines(s, line_id, machine_ids)
    pid = uuid7()
    execute(s, "insert into project (id, tenant_id, line_id, title, description, kind, owner_name, owner_id, sponsor, "
               "status, start_date, due_date, budget, actual_cost, kpi, kpi_baseline, kpi_target, machine_ids, "
               "created_by) values (:id, :t, :l, :title, :d, :kind, :on, :oid, :sp, :st, :sd, :dd, :b, :ac, :kpi, "
               ":kb, :kt, :m, :u)",
            id=pid, t=s.tenant_id, l=line_id, title=title, d=description, kind=kind, on=owner_name, oid=owner_id,
            sp=sponsor, st=status, sd=start_date, dd=due_date, b=budget, ac=actual_cost, kpi=kpi, kb=kpi_baseline,
            kt=kpi_target, m=ids, u=s.user_id)
    return get(s, pid)


def update(s: TenantSession, project_id: UUID, *, title: Any = UNSET, description: Any = UNSET, kind: Any = UNSET,
           owner_name: Any = UNSET, owner_id: Any = UNSET, sponsor: Any = UNSET, start_date: Any = UNSET,
           due_date: Any = UNSET, budget: Any = UNSET, actual_cost: Any = UNSET, kpi: Any = UNSET,
           kpi_baseline: Any = UNSET, kpi_target: Any = UNSET, machine_ids: Any = UNSET) -> Project:
    """Change the given fields (None clears the optional ones). Status changes go through ``set_status``."""
    cur = get(s, project_id)
    sets: dict[str, Any] = {}
    if title is not UNSET:
        sets["title"] = _text("title", title, 1, 200)
    if description is not UNSET:
        sets["description"] = _text("description", description, 0, 4000)
    if kind is not UNSET:
        sets["kind"] = _choice("kind", kind, KINDS)
    if owner_name is not UNSET:
        sets["owner_name"] = _text("owner_name", owner_name, 1, 120)
    if owner_id is not UNSET:
        sets["owner_id"] = owner_id
    if sponsor is not UNSET:
        sets["sponsor"] = None if sponsor is None else (_text("sponsor", sponsor, 0, 120) or None)
    if kpi is not UNSET:
        sets["kpi"] = _choice("kpi", kpi, KPIS)
    for name, v, fn in (("budget", budget, _money), ("actual_cost", actual_cost, _money),
                        ("kpi_baseline", kpi_baseline, _pct), ("kpi_target", kpi_target, _pct)):
        if v is not UNSET:
            sets[name] = fn(name, v)
    sd = cur.start_date if start_date is UNSET else start_date
    dd = cur.due_date if due_date is UNSET else due_date
    _dates(sd, dd)
    if start_date is not UNSET:
        sets["start_date"] = start_date
    if due_date is not UNSET:
        sets["due_date"] = due_date
    if machine_ids is not UNSET:
        sets["machine_ids"] = _check_machines(s, cur.line_id, machine_ids)
    if sets:
        assign = ", ".join(f"{k} = :{k}" for k in sets)       # keys are the fixed names above, never user input
        execute(s, f"update project set {assign}, updated_at = now() where id = :_id", _id=project_id, **sets)
    return get(s, project_id)


def set_status(s: TenantSession, project_id: UUID, status: str, *, completed_on: Optional[date] = None) -> Project:
    """Move a project to any status. ``done`` needs the day it was finished (the result check compares around it);
    leaving ``done`` drops that day and the saved result, so a reopened project is measured again when it is redone."""
    _choice("status", status, STATUSES)
    get(s, project_id)
    if status == "done":
        if completed_on is None:
            raise _bad("completed_on", "a done project needs the day it was finished")
        execute(s, "update project set status = 'done', completed_on = :d, result = null, result_version = null, "
                   "no_result_reason = null, updated_at = now() where id = :id", d=completed_on, id=project_id)
    else:
        execute(s, "update project set status = :st, completed_on = null, result = null, result_version = null, "
                   "no_result_reason = null, updated_at = now() where id = :id", st=status, id=project_id)
    return get(s, project_id)


def save_result(s: TenantSession, project_id: UUID, result: dict[str, Any], version: str) -> Project:
    """Keep the ``rules.project_impact`` output on a done project."""
    cur = get(s, project_id)
    if cur.status != "done":
        raise _bad("status", "a result belongs to a done project", status=cur.status)
    if not version or len(version) > 40:
        raise _bad("result_version", "result version is required")
    execute(s, "update project set result = cast(:r as jsonb), result_version = :v, updated_at = now() where id = :id",
            r=json.dumps(result, default=str), v=version, id=project_id)
    return get(s, project_id)


def delete(s: TenantSession, project_id: UUID) -> bool:
    return execute(s, "delete from project where id = :id", id=project_id) > 0


def list_projects(s: TenantSession, *, line_id: Optional[UUID] = None, plant_id: Optional[UUID] = None,
                  status: Optional[str] = None, cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Project]:
    where, params = [], {}
    if line_id is not None:
        where.append("p.line_id = :l")
        params["l"] = line_id
    if plant_id is not None:
        where.append("l.plant_id = :pl")
        params["pl"] = plant_id
    if status is not None:
        where.append("p.status = :st")
        params["st"] = _choice("status", status, STATUSES)
    # keyset on p.id (paged_by_id orders by bare "id", which is ambiguous in the line join)
    n = clamp_limit(limit)
    key = decode_cursor("projects", cursor)
    where = list(where)
    params = dict(params, _lim=n + 1)
    if key is not None:
        where.append("p.id > :_after")
        params["_after"] = UUID(key[0])
    sql = f"select {_COLS} {_FROM}" + (" where " + " and ".join(where) if where else "") + " order by p.id limit :_lim"
    got = rows(s, sql, **params)
    return Page(items=[_project(r) for r in got[:n]],
                next_cursor=encode_cursor("projects", [got[n - 1].id]) if len(got) > n else None)


def totals(s: TenantSession, *, line_id: Optional[UUID] = None, plant_id: Optional[UUID] = None) -> Totals:
    """Counts by status and budget vs actual cost across every matching project (not just one page)."""
    where, params = [], {}
    if line_id is not None:
        where.append("p.line_id = :l")
        params["l"] = line_id
    if plant_id is not None:
        where.append("l.plant_id = :pl")
        params["pl"] = plant_id
    sql = ("select p.status, count(*) as n, coalesce(sum(p.budget), 0) as budget, coalesce(sum(p.actual_cost), 0) "
           f"as actual {_FROM}" + (" where " + " and ".join(where) if where else "") + " group by p.status")
    got = rows(s, sql, **params)
    return Totals(by_status={r.status: r.n for r in got}, budget=sum((r.budget for r in got), Decimal(0)),
                  actual_cost=sum((r.actual for r in got), Decimal(0)), count=sum(r.n for r in got))


def line_downtime_cost(s: TenantSession, line_id: UUID, machine_ids: Sequence[UUID] = ()) -> Optional[Decimal]:
    """The line's downtime cost per hour: the highest setting among the project's machines, else among the line's
    machines (a stop of one machine stops a serial line). None when no machine has a setting."""
    if machine_ids:
        r = one_or_none(s, "select max(downtime_cost_per_hour) as c from machine where id = any(:ids) and line_id = :l",
                        ids=list(machine_ids), l=line_id)
    else:
        r = one_or_none(s, "select max(downtime_cost_per_hour) as c from machine where line_id = :l", l=line_id)
    return r.c if r is not None else None


# ---- links --------------------------------------------------------------------------------------

def _link(r: Any) -> Link:
    return Link(id=r.id, project_id=r.project_id, kind=r.kind, ref_id=r.ref_id, title=r.title, created_at=r.created_at)


_LINK_SQL = ("select k.id, k.project_id, k.kind, k.ref_id, k.created_at, "
             "coalesce(ip.title, rs.name, wi.title) as title from project_link k "
             "left join improvement_proposal ip on k.kind = 'improvement_proposal' and ip.id = k.ref_id "
             "left join roadmap_scenario rs on k.kind = 'roadmap_scenario' and rs.id = k.ref_id "
             "left join workspace_item wi on k.kind = 'workspace_item' and wi.id = k.ref_id")


def add_link(s: TenantSession, project_id: UUID, kind: str, ref_id: UUID) -> Link:
    """Link an existing proposal, roadmap scenario or workspace item. The target must be visible to the caller
    (a private workspace item of someone else is not). Linking twice returns the first link."""
    _choice("kind", kind, LINK_KINDS)
    get(s, project_id)
    table, _ = _LINK_TITLE[kind]
    require_visible(s, table, ref_id)
    n = one_or_none(s, "select count(*) as n from project_link where project_id = :p", p=project_id).n
    if n >= MAX_LINKS:
        raise _bad("kind", f"at most {MAX_LINKS} links per project")
    execute(s, "insert into project_link (id, tenant_id, project_id, kind, ref_id, created_by) values "
               "(:id, :t, :p, :k, :r, :u) on conflict (project_id, kind, ref_id) do nothing",
            id=uuid7(), t=s.tenant_id, p=project_id, k=kind, r=ref_id, u=s.user_id)
    r = one_or_none(s, _LINK_SQL + " where k.project_id = :p and k.kind = :k and k.ref_id = :r",
                    p=project_id, k=kind, r=ref_id)
    return _link(r)


def list_links(s: TenantSession, project_id: UUID) -> list[Link]:
    get(s, project_id)
    return [_link(r) for r in rows(s, _LINK_SQL + " where k.project_id = :p order by k.created_at, k.id limit :n",
                                   p=project_id, n=MAX_LINKS)]


def remove_link(s: TenantSession, project_id: UUID, link_id: UUID) -> bool:
    get(s, project_id)
    return execute(s, "delete from project_link where id = :id and project_id = :p", id=link_id, p=project_id) > 0


# ---- milestones ---------------------------------------------------------------------------------

def _milestone(r: Any) -> Milestone:
    return Milestone(id=r.id, project_id=r.project_id, title=r.title, due_date=r.due_date, done_on=r.done_on,
                     created_at=r.created_at)


_MS = "id, project_id, title, due_date, done_on, created_at"


def add_milestone(s: TenantSession, project_id: UUID, title: str, due_date: date) -> Milestone:
    title = _text("title", title, 1, 200)
    get(s, project_id)
    if one_or_none(s, "select count(*) as n from project_milestone where project_id = :p", p=project_id).n \
            >= MAX_MILESTONES:
        raise _bad("title", f"at most {MAX_MILESTONES} milestones per project")
    r = one_or_none(s, f"insert into project_milestone (id, tenant_id, project_id, title, due_date) values "
                       f"(:id, :t, :p, :title, :d) returning {_MS}",
                    id=uuid7(), t=s.tenant_id, p=project_id, title=title, d=due_date)
    return _milestone(r)


def update_milestone(s: TenantSession, milestone_id: UUID, *, title: Any = UNSET, due_date: Any = UNSET,
                     done_on: Any = UNSET) -> Milestone:
    cur = one_or_none(s, f"select {_MS} from project_milestone where id = :id", id=milestone_id)
    if cur is None:
        raise StoreNotFound(f"milestone {milestone_id} not found", details={"table": "project_milestone"})
    t = cur.title if title is UNSET else _text("title", title, 1, 200)
    d = cur.due_date if due_date is UNSET else due_date
    done = cur.done_on if done_on is UNSET else done_on
    if d is None:
        raise _bad("due_date", "a milestone needs a due date")
    r = one_or_none(s, f"update project_milestone set title = :t, due_date = :d, done_on = :o, updated_at = now() "
                       f"where id = :id returning {_MS}", t=t, d=d, o=done, id=milestone_id)
    return _milestone(r)


def delete_milestone(s: TenantSession, milestone_id: UUID) -> bool:
    return execute(s, "delete from project_milestone where id = :id", id=milestone_id) > 0


def list_milestones(s: TenantSession, project_id: UUID) -> list[Milestone]:
    get(s, project_id)
    return [_milestone(r) for r in rows(
        s, f"select {_MS} from project_milestone where project_id = :p order by due_date, id limit :n",
        p=project_id, n=MAX_MILESTONES)]


# ---- updates ------------------------------------------------------------------------------------

def _update(r: Any) -> Update:
    return Update(id=r.id, project_id=r.project_id, kind=r.kind, body=r.body, ai_drafted=r.ai_drafted,
                  ai_model=r.ai_model, author_id=r.author_id, created_at=r.created_at)


_UP = "id, project_id, kind, body, ai_drafted, ai_model, author_id, created_at"


def add_update(s: TenantSession, project_id: UUID, kind: str, body: str, *, ai_drafted: bool = False,
               ai_model: Optional[str] = None) -> Update:
    """A note, status change, result or summary. A summary the AI drafted is saved here only by a person (the
    route requires the write scope) and keeps ``ai_drafted`` so readers know where it came from."""
    _choice("kind", kind, UPDATE_KINDS)
    body = _text("body", body, 1, 4000)
    get(s, project_id)
    r = one_or_none(s, f"insert into project_update (id, tenant_id, project_id, kind, body, ai_drafted, ai_model, "
                       f"author_id) values (:id, :t, :p, :k, :b, :ai, :m, :u) returning {_UP}",
                    id=uuid7(), t=s.tenant_id, p=project_id, k=kind, b=body, ai=ai_drafted,
                    m=(ai_model or None) and ai_model[:200], u=s.user_id)
    return _update(r)


def list_updates(s: TenantSession, project_id: UUID) -> list[Update]:
    """Newest first."""
    get(s, project_id)
    return [_update(r) for r in rows(
        s, f"select {_UP} from project_update where project_id = :p order by created_at desc, id desc limit :n",
        p=project_id, n=MAX_UPDATES)]


__all__ = [
    "KINDS", "KPIS", "LINK_KINDS", "STATUSES", "UNSET", "UPDATE_KINDS", "Link", "Milestone", "Project", "Totals",
    "Update", "add_link", "add_milestone", "add_update", "create", "delete", "delete_milestone", "get",
    "line_downtime_cost", "list_links", "list_milestones", "list_projects", "list_updates", "remove_link",
    "save_result", "set_status", "totals", "update", "update_milestone",
]
