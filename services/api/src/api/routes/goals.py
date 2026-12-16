"""Goals that cascade, check-ins and "my scorecard" (brief 225).

GET  /goals/meta                        me, admin?, settings, periods, the people I may set goals for, departments, plants
GET  /goals?period=                     the goals I may see in one period (the tree is built from parent_goal_id)
GET  /goals/{id}                        one goal: history, check-ins, the check-in prefill and how its children add up
POST /goals                             propose (my own) or set (someone who reports to me)
PUT  /goals/{id}                        change it (a change to what was agreed goes back to the other side)
POST /goals/{id}/respond                accept, or send back with a note
POST /goals/{id}/split                  split a goal down to reports
POST /goals/{id}/checkins               the owner's weekly or monthly note
PUT  /goal-settings                     quarterly or yearly; whether peers see each other's goals (admin)
POST /goal-periods                      open the period holding a date (admin)
POST /goal-periods/{id}/close           make it read-only (admin)
POST /goal-periods/{id}/copy            copy its accepted goals into another period (admin)
GET  /me/scorecard                      my goals, KPIs, projects, overdue tickets and what changed since last week

Who may do what is decided in store.goals from the org (brief 223) and the tenant's admins; a status is a fixed rule
(rules.goals). No LLM. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import importlib
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date
from functools import partial
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from rules import goals as goal_rules

from ..core.auth import DEV_USER_ID
from ..core.settings import get_settings
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["goals"])
Kind = Literal["company", "plant", "department", "team", "person"]
Cadence = Literal["weekly", "monthly"]


# ---- what other briefs own -----------------------------------------------------------------------------
# Brief 223 (store.org) and 224 (store.kpi_values) are built in parallel. Until they are installed, goals run with
# "no org" (only admins act for others) and "no data". Both are assumed to take the tenant session first, as every
# store module does.

def _optional(name: str) -> Any:
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as e:
        if e.name != name:
            raise
        return None


class _Org:
    def __init__(self, module: Any, s: Any) -> None:
        for name in ("can_see", "subtree", "manager_of", "owners_of", "department_of"):
            setattr(self, name, partial(getattr(module, name), s))
        for name in ("departments", "name_of"):
            if hasattr(module, name):
                setattr(self, name, partial(getattr(module, name), s))


class _Values:
    def __init__(self, module: Any, s: Any) -> None:
        self.module, self.s = module, s

    def series(self, kpi_key: str, owner_kind: str, owner_id: UUID) -> list[tuple[date, float]]:
        got = self.module.kpi_series(self.s, kpi_key, owner_kind, owner_id, weeks=8)
        return [(v.period_start, float(v.value)) for v in got if v.value is not None]

    def kpis_for(self, user_id: UUID) -> list[dict[str, Any]]:
        return [asdict(v) for v in self.module.kpis_for(self.s, user_id)]


def get_org_factory() -> Any:
    module = _optional("store.org")
    return (lambda s: _Org(module, s)) if module else (lambda s: None)


def get_values_factory() -> Any:
    module = _optional("store.kpi_values")
    return (lambda s: _Values(module, s)) if module else (lambda s: None)


# ---- plumbing ------------------------------------------------------------------------------------------

def _names(s: Any, org: Any):
    """A person's display name: the org's, else the name they carry on a line (brief 126 line members)."""
    cache: dict[UUID, Optional[str]] = {}

    def name(user_id: UUID) -> Optional[str]:
        if user_id not in cache:
            found = getattr(org, "name_of", lambda _u: None)(user_id) if org else None
            if not found:
                found = s.conn.execute(text("select display_name from line_member where user_id = :u "
                                            "order by updated_at desc limit 1"), {"u": user_id}).scalar()
            cache[user_id] = found
        return cache[user_id]

    return name


@contextmanager
def _goals(principal: Any, org_factory: Any, values_factory: Any) -> Iterator[Any]:
    from store import goals

    with tenant_db(principal) as s:
        admin = bool(s.conn.execute(text("select cast(:t as uuid) in (select my_admin_tenant_ids())"),
                                    {"t": str(s.tenant_id)}).scalar())
        if principal.user_id == DEV_USER_ID and get_settings().APP_ENV == "dev":
            admin = True
        org = org_factory(s)
        yield goals.Goals(goals.SqlRepo(s), rules=goal_rules, org=org, values=values_factory(s), actor=s.user_id,
                          is_admin=admin, names=_names(s, org))


# The routes get an opener, not an open session: each runs its own ``with``, so the transaction commits before the
# response leaves.

def _reader(principal: Any = Depends(require("plant:read")), org: Any = Depends(get_org_factory),
            values: Any = Depends(get_values_factory)) -> Any:
    if not principal.has_scope("plant:read"):
        raise HTTPException(403, "Missing scope: plant:read")
    return partial(_goals, principal, org, values)


def _writer(principal: Any = Depends(require("plant:write")), org: Any = Depends(get_org_factory),
            values: Any = Depends(get_values_factory)) -> Any:
    if not principal.has_scope("plant:write"):
        raise HTTPException(403, "Missing scope: plant:write")
    if principal.kind == "service":
        raise HTTPException(403, "Goals are agreed by people: sign in to change them.")
    return partial(_goals, principal, org, values)


def _view(g: Any, goal: Any, closed: set[UUID]) -> dict[str, Any]:
    write = goal.period_id not in closed
    may = write and g._may_write(goal.owner_kind, goal.owner_id, goal.person_id)
    return {**asdict(goal), "closed": not write, "can_edit": may, "is_mine": goal.person_id == g.actor,
            "needs_my_answer": write and goal.agreement == "proposed"
            and (goal.awaiting_id == g.actor or (goal.awaiting_id is None and g.is_admin)),
            "can_check_in": write and goal.person_id == g.actor and goal.agreement == "accepted"}


def _closed(g: Any) -> set[UUID]:
    return {p.id for p in g.periods() if p.closed_at}


def _people(g: Any) -> list[dict[str, Any]]:
    """Who I may set goals for: my direct reports; an admin with no org yet, every member."""
    ids = list(g.org.subtree(g.actor, direct_only=True))
    if not ids and g.is_admin:
        ids = [r[0] for r in g.repo.s.conn.execute(text(
            "select user_id from tenant_member where tenant_id = :t order by user_id limit 500"),
            {"t": g.repo.s.tenant_id})]
    return [{"user_id": u, "name": g._name(u, f"Member {str(u)[-4:]}")} for u in ids]


# ---- bodies --------------------------------------------------------------------------------------------

class GoalIn(BaseModel):
    owner_kind: Kind
    owner_id: UUID
    title: str = Field(min_length=1, max_length=200)
    kpi_key: Optional[str] = Field(default=None, max_length=80)
    project_id: Optional[UUID] = None
    unit: str = Field(default="", max_length=20)
    baseline: float = 0
    target: float = 1
    due: Optional[date] = None
    parent_goal_id: Optional[UUID] = None
    period_id: Optional[UUID] = None
    person_id: Optional[UUID] = None
    person_name: Optional[str] = Field(default=None, max_length=120)
    owner_name: Optional[str] = Field(default=None, max_length=120)
    cadence: Cadence = "weekly"
    note: str = Field(default="", max_length=2000)


class GoalPatch(BaseModel):
    """Only the fields sent change."""
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    kpi_key: Optional[str] = Field(default=None, max_length=80)
    project_id: Optional[UUID] = None
    unit: Optional[str] = Field(default=None, max_length=20)
    baseline: Optional[float] = None
    target: Optional[float] = None
    due: Optional[date] = None
    parent_goal_id: Optional[UUID] = None
    cadence: Optional[Cadence] = None
    note: str = Field(default="", max_length=2000)


class GoalAnswerIn(BaseModel):
    accept: bool
    note: str = Field(default="", max_length=2000)


class GoalPartIn(BaseModel):
    owner_kind: Kind
    owner_id: UUID
    baseline: float = 0
    target: float
    title: Optional[str] = Field(default=None, max_length=200)
    person_id: Optional[UUID] = None
    person_name: Optional[str] = Field(default=None, max_length=120)
    owner_name: Optional[str] = Field(default=None, max_length=120)


class GoalSplitIn(BaseModel):
    parts: list[GoalPartIn] = Field(min_length=1, max_length=100)


class GoalCheckInIn(BaseModel):
    health: Literal["on_track", "at_risk", "off_track"]
    note: str = Field(min_length=1, max_length=2000)


class GoalSettingsIn(BaseModel):
    period_kind: Literal["quarterly", "yearly"]
    peers_see_goals: bool


class GoalPeriodIn(BaseModel):
    day: date


class GoalCopyIn(BaseModel):
    to_period_id: UUID


# ---- routes --------------------------------------------------------------------------------------------

@router.get("/goals/meta")
def meta(db: Any = Depends(_reader)) -> dict[str, Any]:
    with db() as g:
        departments = getattr(g.org, "departments", None)
        plants = [dict(r._mapping) for r in g.repo.s.conn.execute(text(
            "select id, name from plant order by name limit 200"))]
        return {"me": g.actor, "my_name": g._name(g.actor, "Me"), "tenant_id": g.repo.s.tenant_id, "is_admin": g.is_admin,
                "settings": asdict(g.repo.settings()), "periods": [asdict(p) for p in g.periods()],
                "people": _people(g), "plants": plants,
                "departments": [asdict(d) for d in departments()] if departments else []}


@router.get("/goals")
def list_goals(period: Optional[UUID] = None, db: Any = Depends(_reader)) -> dict[str, Any]:
    with db() as g:
        current = g.period(period) if period else g.current_period()
        if current is None:
            return {"period": None, "goals": []}
        shown = g.refresh(g.visible_goals(current.id))
        closed = _closed(g)
        return {"period": asdict(current), "goals": [_view(g, x, closed) for x in shown]}


@router.get("/goals/{goal_id}")
def one_goal(goal_id: UUID, db: Any = Depends(_reader)) -> dict[str, Any]:
    with db() as g:
        goal = g.refresh([g.get(goal_id)])[0]
        children = [x for x in g.repo.goals() if x.parent_goal_id == goal.id]
        may = g._may_write(goal.owner_kind, goal.owner_id, goal.person_id)
        return {"goal": _view(g, goal, _closed(g)), "history": [asdict(e) for e in g.history(goal.id)],
                "checkins": [asdict(c) for c in g.checkins(goal.id)], "prefill": g.prefill(goal.id),
                # the children's targets are only shown to whoever answers for the parent
                "cascade": asdict(g.cascade(goal.id)) if children and may else None}


@router.post("/goals", status_code=201)
def create_goal(body: GoalIn, db: Any = Depends(_writer)) -> dict[str, Any]:
    with db() as g:
        return _view(g, g.create(body.model_dump()), _closed(g))


@router.put("/goals/{goal_id}")
def change_goal(goal_id: UUID, body: GoalPatch, db: Any = Depends(_writer)) -> dict[str, Any]:
    with db() as g:
        changes = body.model_dump(exclude_unset=True)
        note = changes.pop("note", "")
        return _view(g, g.edit(goal_id, changes, note), _closed(g))


@router.post("/goals/{goal_id}/respond")
def answer_goal(goal_id: UUID, body: GoalAnswerIn, db: Any = Depends(_writer)) -> dict[str, Any]:
    with db() as g:
        return _view(g, g.respond(goal_id, body.accept, body.note), _closed(g))


@router.post("/goals/{goal_id}/split", status_code=201)
def split_goal(goal_id: UUID, body: GoalSplitIn, db: Any = Depends(_writer)) -> dict[str, Any]:
    with db() as g:
        made = g.split(goal_id, [p.model_dump() for p in body.parts])
        closed = _closed(g)
        return {"goals": [_view(g, x, closed) for x in made], "cascade": asdict(g.cascade(goal_id))}


@router.post("/goals/{goal_id}/checkins", status_code=201)
def add_checkin(goal_id: UUID, body: GoalCheckInIn, db: Any = Depends(_writer)) -> dict[str, Any]:
    with db() as g:
        return asdict(g.check_in(goal_id, body.health, body.note))


@router.put("/goal-settings")
def change_settings(body: GoalSettingsIn, db: Any = Depends(_writer)) -> dict[str, Any]:
    with db() as g:
        return asdict(g.save_settings(body.period_kind, body.peers_see_goals))


@router.post("/goal-periods", status_code=201)
def open_period(body: GoalPeriodIn, db: Any = Depends(_writer)) -> dict[str, Any]:
    with db() as g:
        return asdict(g.open_period(body.day))


@router.post("/goal-periods/{period_id}/close")
def close_period(period_id: UUID, db: Any = Depends(_writer)) -> dict[str, Any]:
    with db() as g:
        return asdict(g.close_period(period_id))


@router.post("/goal-periods/{period_id}/copy", status_code=201)
def copy_period(period_id: UUID, body: GoalCopyIn, db: Any = Depends(_writer)) -> dict[str, Any]:
    with db() as g:
        return {"copied": len(g.copy_forward(period_id, body.to_period_id))}


@router.get("/me/scorecard")
def scorecard(db: Any = Depends(_reader)) -> dict[str, Any]:
    with db() as g:
        card = g.scorecard()
        closed = _closed(g)
        return {**card, "goals": [_view(g, x, closed) for x in card["goals"]],
                "to_answer": [_view(g, x, closed) for x in card["to_answer"]]}
