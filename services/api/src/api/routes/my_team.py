"""Manager views (brief 226): my team, everyone under me, their projects, department pages and 1:1 prep.

GET  /my-team                              one row per direct report (or everyone under me), filtered, by name
GET  /my-team/rollup                       goals and KPIs per department in my subtree, and what is slipping and why
GET  /my-team/projects                     every project owned by someone under me, or on my line or project (dotted)
GET  /my-team/departments?plant_id=        plant leadership: all departments of one plant side by side
GET  /my-team/departments/{id}?plant_id=   one department's goals, KPIs, people, projects and open work
GET  /my-team/one-on-one/{person_id}       1:1 prep for someone under me
PUT  /my-team/one-on-one/{person_id}/notes the shared notes (manager's side)
POST /my-team/one-on-one/{person_id}/met   we met: "changed since" starts from now
GET  /my-team/shared-notes                 the notes my managers share with me
PUT  /my-team/shared-notes/{leader_id}     the shared notes (my side)
PUT  /my-team/weekly-note                  opt in or out of the weekly note

Who sees what is decided on the server by ``rules.my_team``: a person is opened only from above on the solid line (404
otherwise), a dotted line gives that line or project only, and nobody is ranked. Fixed rules, no AI. Read-only toward
PLCs, MES and CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules import my_team as R

from ..db import tenant_db
from ..deps import require

router = APIRouter(prefix="/my-team", tags=["my-team"])


class TeamGoalCounts(BaseModel):
    on_track: int
    at_risk: int
    off_track: int


class TeamKpi(BaseModel):
    key: str
    name: str
    unit: str
    value: Optional[float]
    status: str                                   # live | partial | no_data
    feed_hint: str


class TeamPersonRow(BaseModel):
    user_id: str
    name: str
    title: str
    level: Optional[str]
    plant_id: Optional[str]
    department: Optional[str]
    department_id: Optional[str]
    reports: int
    goals: TeamGoalCounts
    kpis: list[TeamKpi]
    projects_at_risk: int
    overdue_tickets: int
    last_checkin: Optional[str]


class TeamNamed(BaseModel):
    id: str
    name: str


class TeamProjectRef(BaseModel):
    id: str
    title: str


class TeamDottedRow(BaseModel):
    """Someone outside my chain working on my line or project: that work only."""
    user_id: str
    name: str
    target_kind: str
    target_id: str
    projects: list[TeamProjectRef]
    overdue_tickets: int


class TeamOut(BaseModel):
    manager_id: str
    manager_name: str
    scope: str
    total: int
    rows: list[TeamPersonRow]
    next_cursor: Optional[str]
    dotted: list[TeamDottedRow]
    departments: list[TeamNamed]
    plants: list[TeamNamed]
    levels: list[str]
    weekly_note: bool


class TeamSlip(BaseModel):
    user_id: str
    name: str
    kind: str                                     # goal_off_track | kpi_worsening | no_checkin
    reason: str
    ref: str
    department: str


class TeamKpiCount(BaseModel):
    key: str
    name: str
    unit: str
    owners: int
    worsening: int
    no_data: int


class TeamDepartmentRollup(BaseModel):
    id: str
    name: str
    people: int
    goals: TeamGoalCounts
    kpis: list[TeamKpiCount]
    slips: int


class TeamRollupOut(BaseModel):
    departments: list[TeamDepartmentRollup]
    slips: list[TeamSlip]


class TeamGoalRef(BaseModel):
    id: str
    title: str


class TeamProject(BaseModel):
    id: str
    title: str
    line_id: str
    line_name: str
    owner_id: str
    owner_name: str
    department: Optional[str]
    status: str
    start_date: Optional[str]
    due_date: Optional[str]
    overdue: bool
    health: Optional[str]
    risk_reason: Optional[str]
    goals: list[TeamGoalRef]
    via: str                                      # subtree | dotted | department


class TeamProjectsOut(BaseModel):
    projects: list[TeamProject]


class TeamPlantView(BaseModel):
    plant_id: str
    plant_name: str
    plants: list[TeamNamed]
    departments: list[TeamDepartmentRollup]


class TeamDepartmentGoal(BaseModel):
    id: str
    title: str
    status: str
    due: Optional[str]


class TeamOpenWork(BaseModel):
    open: int
    overdue: int
    waiting: int


class TeamDepartmentOut(BaseModel):
    id: str
    name: str
    plant_id: Optional[str]
    whole: bool                                   # False: the people listed are only the ones under you
    goals: TeamGoalCounts
    kpis: list[TeamKpiCount]
    department_goals: list[TeamDepartmentGoal]
    people_count: int
    people: list[TeamPersonRow]
    projects: list[TeamProject]
    open_work: TeamOpenWork


class TeamCheckin(BaseModel):
    on: Optional[str]
    status: str
    note: str


class TeamGoal(BaseModel):
    id: str
    title: str
    status: str
    due: Optional[str]
    checkins: list[TeamCheckin]


class TeamWins(BaseModel):
    minutes_per_day: float
    value_per_year: float
    projects: list[TeamProjectRef]
    verified_tickets: list[TeamProjectRef]


class TeamStuck(BaseModel):
    kind: str
    reason: str
    href: str


class TeamChange(BaseModel):
    on: Optional[str]
    text: str
    href: str


class TeamNotes(BaseModel):
    notes: str
    updated_at: Optional[datetime]
    last_met_at: Optional[datetime]


class TeamPrepOut(BaseModel):
    user_id: str
    name: str
    title: str
    level: Optional[str]
    department: Optional[str]
    since: str
    goals: list[TeamGoal]
    wins: TeamWins
    stuck: list[TeamStuck]
    changes: list[TeamChange]
    shared: TeamNotes


class TeamSharedNote(TeamNotes):
    leader_id: str
    leader_name: str


class TeamSharedNotesOut(BaseModel):
    items: list[TeamSharedNote]


class TeamNotesIn(BaseModel):
    notes: str = Field(max_length=8000)
    updated_at: Optional[datetime] = None         # the version the writer started from


class TeamWeeklyNote(BaseModel):
    enabled: bool


class SqlSource:
    """One tenant session per request: the org, goal and KPI reads plus this brief's tables."""

    def __init__(self, s: Any):
        from store import manager_views as st

        self.s, self.st = s, st
        try:
            self.reader = st.Readers(s, kpi_def=R.library_def, result_facts=R.result_facts)
        except st.NotReady:
            raise HTTPException(503, "The org chart is not set up yet, so there is no team to show.")

    def plant_names(self) -> dict[str, str]:
        from store import rollup

        return dict(rollup.plants(self.s))

    def note(self, leader: str, report: str) -> Any:
        return self.st.get_one_on_one(self.s, leader, report)

    def save_notes(self, leader: str, report: str, notes: str, seen: Optional[datetime]) -> Any:
        return self.st.save_notes(self.s, leader, report, notes, seen)

    def mark_met(self, leader: str, report: str) -> Any:
        return self.st.mark_met(self.s, leader, report)

    def weekly_note_on(self) -> bool:
        return self.st.weekly_note_on(self.s)

    def set_weekly_note(self, on: bool) -> None:
        self.st.set_weekly_note(self.s, on)


@contextmanager
def _source(principal: Any) -> Iterator[Any]:
    with tenant_db(principal) as s:
        yield SqlSource(s)


def _today() -> date:
    return datetime.now(timezone.utc).date()


@contextmanager
def _view(principal: Any) -> Iterator[tuple[Any, str]]:
    """(source, my user id). The rules' refusals become 403/404; people views are for people, not API keys."""
    if principal.kind != "user" or principal.user_id is None:
        raise HTTPException(403, "These views are for signed-in people.")
    with _source(principal) as src:
        try:
            yield src, str(principal.user_id)
        except R.NotVisible:
            raise HTTPException(404, "Person not found")
        except R.NotFound:
            raise HTTPException(404, "Department not found")
        except R.Forbidden:
            raise HTTPException(403, "This page is for the department's managers and plant leadership.")


def _refs(ids: list[str], names: dict[str, str]) -> list[TeamNamed]:
    return sorted((TeamNamed(id=i, name=names.get(i, i)) for i in ids), key=lambda x: x.name)


def _notes(n: Any) -> dict[str, Any]:
    return {"notes": n.notes, "updated_at": n.updated_at, "last_met_at": n.last_met_at}


@router.get("", response_model=TeamOut)
def my_team(scope: Literal["direct", "all"] = "direct", manager_id: Optional[str] = Query(None, max_length=64),
            department: Optional[str] = Query(None, max_length=64), plant: Optional[str] = Query(None, max_length=64),
            level: Optional[str] = Query(None, max_length=40), cursor: Optional[str] = Query(None, max_length=64),
            limit: int = Query(R.PAGE, ge=1, le=200), principal=Depends(require("plant:read"))) -> TeamOut:
    with _view(principal) as (src, me):
        out = R.team(src.reader, me, today=_today(), manager_id=manager_id, scope=scope, department=department,
                     plant=plant, level=level, cursor=cursor, limit=limit)
        out["plants"] = _refs(out["plants"], src.plant_names())
        return TeamOut(**out, weekly_note=src.weekly_note_on())


@router.get("/rollup", response_model=TeamRollupOut)
def team_rollup(principal=Depends(require("plant:read"))) -> TeamRollupOut:
    with _view(principal) as (src, me):
        return TeamRollupOut(**R.rollup(src.reader, me, today=_today()))


@router.get("/projects", response_model=TeamProjectsOut)
def team_projects(principal=Depends(require("plant:read"))) -> TeamProjectsOut:
    with _view(principal) as (src, me):
        return TeamProjectsOut(**R.projects_under(src.reader, me, today=_today()))


@router.get("/departments", response_model=TeamPlantView)
def plant_departments(plant_id: Optional[str] = Query(None, max_length=64),
                      principal=Depends(require("plant:read"))) -> TeamPlantView:
    with _view(principal) as (src, me):
        names = src.plant_names()
        pid = plant_id or R.home_plant(src.reader, me) or next(iter(sorted(names, key=names.get)), None)
        if pid is None:
            raise HTTPException(404, "No plant yet")
        out = R.plant(src.reader, me, pid, today=_today())
        return TeamPlantView(**out, plant_name=names.get(pid, pid), plants=_refs(list(names), names))


@router.get("/departments/{department_id}", response_model=TeamDepartmentOut)
def department_page(department_id: str, plant_id: Optional[str] = Query(None, max_length=64),
                    principal=Depends(require("plant:read"))) -> TeamDepartmentOut:
    with _view(principal) as (src, me):
        out = R.department(src.reader, me, department_id, today=_today(), plant_id=plant_id)
        return TeamDepartmentOut(**out)


@router.get("/one-on-one/{person_id}", response_model=TeamPrepOut)
def one_on_one(person_id: str, principal=Depends(require("plant:read"))) -> TeamPrepOut:
    with _view(principal) as (src, me):
        R.ensure_open(src.reader, me, person_id)          # before the notes are read
        note = src.note(me, person_id)
        since = note.last_met_at.date() if note.last_met_at else None
        return TeamPrepOut(**R.prep(src.reader, me, person_id, since=since, today=_today()), shared=_notes(note))


@router.put("/one-on-one/{person_id}/notes", response_model=TeamNotes)
def save_notes(person_id: str, body: TeamNotesIn, principal=Depends(require("plant:read"))) -> TeamNotes:
    with _view(principal) as (src, me):
        R.ensure_open(src.reader, me, person_id)
        return TeamNotes(**_notes(src.save_notes(me, person_id, body.notes, body.updated_at)))


@router.post("/one-on-one/{person_id}/met", response_model=TeamNotes)
def met(person_id: str, principal=Depends(require("plant:read"))) -> TeamNotes:
    with _view(principal) as (src, me):
        R.ensure_open(src.reader, me, person_id)
        return TeamNotes(**_notes(src.mark_met(me, person_id)))


@router.get("/shared-notes", response_model=TeamSharedNotesOut)
def shared_notes(principal=Depends(require("plant:read"))) -> TeamSharedNotesOut:
    with _view(principal) as (src, me):
        return TeamSharedNotesOut(items=[TeamSharedNote(leader_id=x, leader_name=src.reader.name_of(x),
                                                        **_notes(src.note(x, me)))
                                         for x in R.leaders_of(src.reader, me)])


@router.put("/shared-notes/{leader_id}", response_model=TeamNotes)
def save_shared_notes(leader_id: str, body: TeamNotesIn, principal=Depends(require("plant:read"))) -> TeamNotes:
    with _view(principal) as (src, me):
        if leader_id not in R.leaders_of(src.reader, me):
            raise R.NotVisible(leader_id)
        return TeamNotes(**_notes(src.save_notes(leader_id, me, body.notes, body.updated_at)))


@router.put("/weekly-note", response_model=TeamWeeklyNote)
def weekly_note(body: TeamWeeklyNote, principal=Depends(require("plant:read"))) -> TeamWeeklyNote:
    with _view(principal) as (src, _):
        src.set_weekly_note(body.enabled)
        return TeamWeeklyNote(enabled=src.weekly_note_on())


__all__ = ["router"]
