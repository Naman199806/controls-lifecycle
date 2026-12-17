"""Engineering projects per line, plant roll-up, and the KPI result check (brief 124).

GET    /lines/{id}/projects                 projects of a line (status filter, cursor) + totals
POST   /lines/{id}/projects                 create a project
GET    /plants/{id}/projects                plant roll-up: status, owner, due date, budget vs actual, target KPI
GET    /projects/{id}                       one project: links, milestones (timeline), updates, result, payback
PUT    /projects/{id}                       change fields
DELETE /projects/{id}
POST   /projects/{id}/status                move along idea | planned | in_progress | done | dropped; done runs the check
POST   /projects/{id}/result-check          run the check again (more production days may exist now)
POST   /projects/{id}/links                 link an improvement proposal, roadmap scenario or workspace item (no copy)
DELETE /projects/{id}/links/{link_id}
POST   /projects/{id}/milestones            add a milestone
PUT    /project-milestones/{id}             rename, move, mark done
DELETE /project-milestones/{id}
POST   /projects/{id}/updates               a note, or a summary / next steps a person saved (ai_drafted keeps its origin)

The result is deterministic: ``rules.project_impact`` compares the target KPI before and after from the line's MES
data (same shifts, at least 10 production days each side, planned downtime excluded) and says improved, no change,
worse or not enough data, with the data window and source. Payback is the actual cost against the dollar value of
the measured change, priced at the line's downtime cost setting. Nothing here uses an LLM. Read-only toward the plant.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules.impact import ImpactResult

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["projects"])
log = logging.getLogger("api.projects")

PAGE = 50
Kind = Literal["quick_fix", "improvement", "retrofit", "capex", "npi"]
Status = Literal["idea", "planned", "in_progress", "done", "dropped"]
Kpi = Literal["oee", "availability", "performance", "quality"]
LinkKind = Literal["improvement_proposal", "roadmap_scenario", "workspace_item"]
UpdateKind = Literal["note", "summary", "next_steps"]
LABEL = "Rules and your MES data · deterministic · a person decides"


def _repo():
    from store import projects  # not re-exported by store/__init__ yet (see PR notes)

    return projects


def get_projects_now() -> datetime:
    return datetime.now(timezone.utc)


# ---- schemas ------------------------------------------------------------------------------------

class EngProjectIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: Kind
    owner_name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)
    sponsor: Optional[str] = Field(default=None, max_length=120)
    status: Literal["idea", "planned", "in_progress", "dropped"] = "idea"
    start_date: Optional[date] = None
    due_date: Optional[date] = None
    budget: Optional[Decimal] = Field(default=None, ge=0)
    actual_cost: Optional[Decimal] = Field(default=None, ge=0)
    kpi: Kpi = "oee"
    kpi_baseline: Optional[Decimal] = Field(default=None, ge=0, le=200, description="Percent before the project")
    kpi_target: Optional[Decimal] = Field(default=None, ge=0, le=200, description="Percent the project aims for")
    machine_ids: list[UUID] = Field(default_factory=list, max_length=50)


class ProjectPatch(BaseModel):
    """Only the fields sent change; null clears the optional ones."""
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    kind: Optional[Kind] = None
    owner_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=4000)
    sponsor: Optional[str] = Field(default=None, max_length=120)
    start_date: Optional[date] = None
    due_date: Optional[date] = None
    budget: Optional[Decimal] = Field(default=None, ge=0)
    actual_cost: Optional[Decimal] = Field(default=None, ge=0)
    kpi: Optional[Kpi] = None
    kpi_baseline: Optional[Decimal] = Field(default=None, ge=0, le=200)
    kpi_target: Optional[Decimal] = Field(default=None, ge=0, le=200)
    machine_ids: Optional[list[UUID]] = Field(default=None, max_length=50)


class ProjectStatusIn(BaseModel):
    status: Status
    completed_on: Optional[date] = Field(default=None, description="Day it was finished (done only); default today")
    no_result_reason: Optional[str] = Field(default=None, max_length=1000,
                                            description="Done without a measured result: why there is none")


class ProjectLinkIn(BaseModel):
    kind: LinkKind
    ref_id: UUID


class ProjectMilestoneIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    due_date: date


class ProjectMilestonePatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    due_date: Optional[date] = None
    done_on: Optional[date] = Field(default=None, description="null marks it not done")


class ProjectUpdateIn(BaseModel):
    kind: UpdateKind = "note"
    body: str = Field(min_length=1, max_length=4000)
    ai_drafted: bool = False
    ai_model: Optional[str] = Field(default=None, max_length=200)


class ProjectSideOut(BaseModel):
    start: date
    end: date = Field(description="Exclusive")
    production_days: int
    value: Optional[float] = Field(description="The KPI over the window, percent")
    planned_production_minutes: float
    planned_downtime_minutes: float
    periods: int


class ProjectImpactOut(BaseModel):
    kpi: str
    kpi_label: str
    label: Literal["improved", "no_change", "worse", "not_enough_data"]
    headline: str = Field(description='For example "improved, +3.1 OEE points"')
    delta_points: Optional[float]
    threshold_points: Optional[float] = Field(description="The noise band: the change must exceed it")
    confidence: Literal["high", "medium", "low", "none"]
    reason: Optional[str] = Field(description="Why there is no number")
    before: ProjectSideOut
    after: ProjectSideOut
    shifts: list[str]
    warnings: list[str]
    target_reached: Optional[bool]
    formula: dict[str, str]
    data_sources: list[str]
    source: str
    calculator_version: str


class ProjectPaybackOut(BaseModel):
    status: Literal["ok", "no_gain", "needs_cost", "needs_downtime_cost", "needs_result"]
    message: str
    actual_cost: Optional[float]
    downtime_cost_per_hour: Optional[float]
    minutes_gained_per_day: Optional[float]
    value_per_day: Optional[float]
    production_days_per_year: Optional[float]
    value_per_year: Optional[float]
    payback_months: Optional[float]
    formula: str


class ProjectResultOut(BaseModel):
    impact: ProjectImpactOut
    payback: ProjectPaybackOut
    downtime: Optional[ImpactResult] = Field(
        default=None, description="rules.impact (brief 140): MTTR, repeat stops and downtime minutes recovered "
                                  "before vs after the change, with formulas and checks; null on older results")
    label: str = LABEL


class ProjectLinkOut(BaseModel):
    id: UUID
    kind: LinkKind
    ref_id: UUID
    title: Optional[str] = Field(description="Read live from the linked item, never copied")
    href: Optional[str]


class ProjectMilestoneOut(BaseModel):
    id: UUID
    title: str
    due_date: date
    done_on: Optional[date]
    overdue: bool


class ProjectUpdateOut(BaseModel):
    id: UUID
    kind: str
    body: str
    ai_drafted: bool
    ai_model: Optional[str]
    created_at: datetime


class EngProjectOut(BaseModel):
    id: UUID
    line_id: UUID
    line_name: str
    title: str
    description: str
    kind: Kind
    owner_name: str
    sponsor: Optional[str]
    status: Status
    start_date: Optional[date]
    due_date: Optional[date]
    overdue: bool
    budget: Optional[float]
    actual_cost: Optional[float]
    over_budget: bool
    kpi: Kpi
    kpi_baseline: Optional[float]
    kpi_target: Optional[float]
    machine_ids: list[UUID]
    completed_on: Optional[date]
    result_headline: Optional[str]
    created_at: datetime
    updated_at: datetime


class ProjectDetailOut(EngProjectOut):
    links: list[ProjectLinkOut]
    milestones: list[ProjectMilestoneOut]
    updates: list[ProjectUpdateOut]
    result: Optional[ProjectResultOut]
    downtime_cost_per_hour: Optional[float] = Field(description="The line's setting used for payback")


class ProjectTotalsOut(BaseModel):
    count: int
    by_status: dict[str, int]
    budget: float
    actual_cost: float


class ProjectListOut(BaseModel):
    items: list[EngProjectOut]
    next_cursor: Optional[str]
    totals: ProjectTotalsOut


# ---- mapping ------------------------------------------------------------------------------------

def _f(v: Any) -> Optional[float]:
    return None if v is None else float(v)


def _headline(p: Any) -> Optional[str]:
    from rules.project_impact import Impact, headline

    if not p.result:
        return None
    return headline(Impact.model_validate(p.result))


def project_out(p: Any, today: date) -> EngProjectOut:
    open_ = p.status not in ("done", "dropped")
    return EngProjectOut(
        id=p.id, line_id=p.line_id, line_name=p.line_name, title=p.title, description=p.description, kind=p.kind,
        owner_name=p.owner_name, sponsor=p.sponsor, status=p.status, start_date=p.start_date, due_date=p.due_date,
        overdue=bool(open_ and p.due_date and p.due_date < today), budget=_f(p.budget),
        actual_cost=_f(p.actual_cost),
        over_budget=bool(p.budget is not None and p.actual_cost is not None and p.actual_cost > p.budget), kpi=p.kpi,
        kpi_baseline=_f(p.kpi_baseline), kpi_target=_f(p.kpi_target), machine_ids=list(p.machine_ids),
        completed_on=p.completed_on, result_headline=_headline(p), created_at=p.created_at, updated_at=p.updated_at)


def _link_href(kind: str, ref_id: UUID, line_id: UUID) -> Optional[str]:
    return {"improvement_proposal": f"/lines/{line_id}/proposals", "roadmap_scenario": f"/lines/{line_id}/roadmap",
            "workspace_item": f"/workspace/{ref_id}"}.get(kind)


def _impact_out(i: Any) -> ProjectImpactOut:
    from rules.project_impact import headline

    return ProjectImpactOut(**i.model_dump(), headline=headline(i))


def _result_out(s: Any, p: Any) -> Optional[ProjectResultOut]:
    from rules.project_impact import Impact, payback

    if not p.result:
        return None
    impact = Impact.model_validate(p.result)
    cost = _repo().line_downtime_cost(s, p.line_id, p.machine_ids)
    pb = payback(impact, actual_cost=_f(p.actual_cost), downtime_cost_per_hour=_f(cost))
    dt = p.result.get("downtime") if isinstance(p.result, dict) else None
    return ProjectResultOut(impact=_impact_out(impact), payback=ProjectPaybackOut(**pb.model_dump()),
                            downtime=ImpactResult.model_validate(dt) if dt else None)


def detail_out(s: Any, p: Any, today: date) -> ProjectDetailOut:
    repo = _repo()
    base = project_out(p, today)
    cost = repo.line_downtime_cost(s, p.line_id, p.machine_ids)
    return ProjectDetailOut(
        **base.model_dump(),
        links=[ProjectLinkOut(id=k.id, kind=k.kind, ref_id=k.ref_id, title=k.title,
                              href=_link_href(k.kind, k.ref_id, p.line_id)) for k in repo.list_links(s, p.id)],
        milestones=[ProjectMilestoneOut(id=m.id, title=m.title, due_date=m.due_date, done_on=m.done_on,
                                        overdue=m.done_on is None and m.due_date < today)
                    for m in repo.list_milestones(s, p.id)],
        updates=[ProjectUpdateOut(id=u.id, kind=u.kind, body=u.body, ai_drafted=u.ai_drafted, ai_model=u.ai_model,
                                  created_at=u.created_at) for u in repo.list_updates(s, p.id)],
        result=_result_out(s, p), downtime_cost_per_hour=_f(cost))


def _totals_out(t: Any) -> ProjectTotalsOut:
    return ProjectTotalsOut(count=t.count, by_status=t.by_status, budget=float(t.budget),
                            actual_cost=float(t.actual_cost))


# ---- the result check ---------------------------------------------------------------------------

def run_result_check(s: Any, p: Any, as_of: datetime) -> Any:
    """Compare the project's target KPI before and after ``completed_on`` from the line's MES rows and save it."""
    from rules.kpi import Period, Stop
    from rules.project_impact import (
        CALCULATOR_VERSION, DEFAULT_WINDOW_DAYS, assess,
    )
    from store import kpis as kpi_store  # not re-exported by store/__init__ yet (see PR notes)

    assert p.completed_on is not None
    lo = datetime.combine(p.completed_on - timedelta(days=DEFAULT_WINDOW_DAYS), datetime.min.time(), timezone.utc)
    hi = max(as_of, datetime.combine(p.completed_on, datetime.min.time(), timezone.utc)) + timedelta(days=1)
    runs = kpi_store.runs_for_line(s, p.line_id, lo, hi)
    events = kpi_store.events_for_line(s, p.line_id, lo, hi)
    periods = [Period(line_id=str(r.line_id) if r.line_id else None,
                      machine_id=str(r.machine_id) if r.machine_id else None, shift=r.shift, start=r.started_at,
                      end=r.ended_at, good=r.good, scrap=r.scrap, ideal_cycle_seconds=r.ideal_cycle_seconds,
                      ref=f"{r.source_file or 'MES import'} row {r.source_row}") for r in runs]
    stops = [Stop(line_id=str(e.line_id) if e.line_id else None,
                  machine_id=str(e.machine_id) if e.machine_id else None, start=e.started_at, end=e.ended_at,
                  planned=e.planned, reason_code=e.reason_code, reason_text=e.reason_text,
                  ref=f"{e.source_file or 'MES import'} row {e.source_row}") for e in events]
    impact = assess(periods, stops, kpi=p.kpi, change_on=p.completed_on, as_of=as_of, line_id=str(p.line_id),
                    target=_f(p.kpi_target))
    result = impact.model_dump(mode="json")
    # Downtime minutes recovered: the one rule (rules.impact), same windows length as the KPI check.
    from rules import impact as im

    from ..reports.impact import orders_from_work_orders, stops_from_events
    from ..reports.line_health import orders_in

    as_of_day = as_of.astimezone(timezone.utc).date() if as_of.tzinfo else as_of.date()
    bw, aw = im.pilot_windows(p.completed_on, as_of_day, days=DEFAULT_WINDOW_DAYS)
    cost = _f(_repo().line_downtime_cost(s, p.line_id, p.machine_ids))
    result["downtime"] = im.compute(
        baseline=bw, pilot=aw, stops=stops_from_events(events),
        work_orders=orders_from_work_orders(orders_in(s, p.line_id, bw.start, aw.end)),
        plant_cost_per_hour=cost if cost and cost > 0 else None,
        plant_cost_source="The line's downtime cost setting." if cost and cost > 0 else None,
    ).model_dump(mode="json")
    return _repo().save_result(s, p.id, result, CALCULATOR_VERSION)


# ---- routes -------------------------------------------------------------------------------------

@contextmanager
def _db(principal: Any, scope: str) -> Iterator[Any]:
    """A tenant session after an explicit scope check (a person saves things; read-only keys cannot)."""
    if not principal.has_scope(scope):
        raise HTTPException(403, f"Missing scope: {scope}")
    with tenant_db(principal) as s:
        yield s


def _today(now: datetime) -> date:
    return now.astimezone(timezone.utc).date()


@router.get("/lines/{line_id}/projects", response_model=ProjectListOut)
def list_line_projects(line_id: UUID, status: Optional[Status] = None, cursor: Optional[str] = None,
                       limit: int = Query(default=PAGE, ge=1, le=200), principal=Depends(require("plant:read")),
                       now: datetime = Depends(get_projects_now)) -> ProjectListOut:
    repo = _repo()
    with _db(principal, "plant:read") as s:
        from store import lines
        lines.get(s, line_id)                                   # 404 for another tenant's line
        page = repo.list_projects(s, line_id=line_id, status=status, cursor=cursor, limit=limit)
        totals = repo.totals(s, line_id=line_id)
    return ProjectListOut(items=[project_out(p, _today(now)) for p in page.items], next_cursor=page.next_cursor,
                          totals=_totals_out(totals))


@router.get("/plants/{plant_id}/projects", response_model=ProjectListOut)
def list_plant_projects(plant_id: UUID, status: Optional[Status] = None, cursor: Optional[str] = None,
                        limit: int = Query(default=PAGE, ge=1, le=200), principal=Depends(require("plant:read")),
                        now: datetime = Depends(get_projects_now)) -> ProjectListOut:
    repo = _repo()
    with _db(principal, "plant:read") as s:
        from store import plants
        plants.get(s, plant_id)
        page = repo.list_projects(s, plant_id=plant_id, status=status, cursor=cursor, limit=limit)
        totals = repo.totals(s, plant_id=plant_id)
    return ProjectListOut(items=[project_out(p, _today(now)) for p in page.items], next_cursor=page.next_cursor,
                          totals=_totals_out(totals))


@router.post("/lines/{line_id}/projects", response_model=ProjectDetailOut, status_code=201)
def create_project(line_id: UUID, body: EngProjectIn, principal=Depends(require("plant:write")),
                   now: datetime = Depends(get_projects_now)) -> ProjectDetailOut:
    with _db(principal, "plant:write") as s:
        p = _repo().create(s, line_id, **body.model_dump())
        return detail_out(s, p, _today(now))


@router.get("/projects/{project_id}", response_model=ProjectDetailOut)
def get_project(project_id: UUID, principal=Depends(require("plant:read")),
                now: datetime = Depends(get_projects_now)) -> ProjectDetailOut:
    with _db(principal, "plant:read") as s:
        return detail_out(s, _repo().get(s, project_id), _today(now))


@router.put("/projects/{project_id}", response_model=ProjectDetailOut)
def update_project(project_id: UUID, body: ProjectPatch, principal=Depends(require("plant:write")),
                   now: datetime = Depends(get_projects_now)) -> ProjectDetailOut:
    fields = body.model_dump(exclude_unset=True)
    for required in ("title", "kind", "owner_name", "kpi", "machine_ids"):
        if required in fields and fields[required] is None:
            raise HTTPException(422, f"{required} cannot be cleared")
    with _db(principal, "plant:write") as s:
        return detail_out(s, _repo().update(s, project_id, **fields), _today(now))


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: UUID, principal=Depends(require("plant:write"))) -> None:
    with _db(principal, "plant:write") as s:
        repo = _repo()
        repo.get(s, project_id)
        repo.delete(s, project_id)


@router.post("/projects/{project_id}/status", response_model=ProjectDetailOut)
def set_project_status(project_id: UUID, body: ProjectStatusIn, principal=Depends(require("plant:write")),
                       now: datetime = Depends(get_projects_now)) -> ProjectDetailOut:
    """Done runs the result check from the line's data; the same call again after more production days re-runs it."""
    repo = _repo()
    with _db(principal, "plant:write") as s:
        if body.status == "done":
            done_on = body.completed_on or _today(now)
            if done_on > _today(now):
                raise HTTPException(422, "completed_on cannot be in the future")
            p = repo.set_status(s, project_id, "done", completed_on=done_on)
            p = run_result_check(s, p, now)
            # Brief 238: close only with a result, or with the reason there is none (a 409 rolls the whole call back).
            from rules.project_health import close_problem, verified_result

            problem = close_problem(p.result, body.no_result_reason)
            if problem:
                raise HTTPException(409, problem)
            note = f"Marked done on {done_on.isoformat()}."
            if verified_result(p.result) is None:
                from store import project_health

                reason = body.no_result_reason.strip()
                project_health.set_no_result_reason(s, project_id, reason)
                note += f" No measurable result: {reason}"
            repo.add_update(s, project_id, "status", note)
        else:
            p = repo.set_status(s, project_id, body.status)
            repo.add_update(s, project_id, "status", f"Status set to {body.status.replace('_', ' ')}.")
        return detail_out(s, p, _today(now))


@router.post("/projects/{project_id}/result-check", response_model=ProjectDetailOut)
def recheck_result(project_id: UUID, principal=Depends(require("plant:write")),
                   now: datetime = Depends(get_projects_now)) -> ProjectDetailOut:
    with _db(principal, "plant:write") as s:
        p = _repo().get(s, project_id)
        if p.status != "done":
            raise HTTPException(409, "The result check runs on a done project")
        return detail_out(s, run_result_check(s, p, now), _today(now))


@router.post("/projects/{project_id}/links", response_model=ProjectDetailOut, status_code=201)
def add_project_link(project_id: UUID, body: ProjectLinkIn, principal=Depends(require("plant:write")),
                     now: datetime = Depends(get_projects_now)) -> ProjectDetailOut:
    with _db(principal, "plant:write") as s:
        repo = _repo()
        repo.add_link(s, project_id, body.kind, body.ref_id)
        return detail_out(s, repo.get(s, project_id), _today(now))


@router.delete("/projects/{project_id}/links/{link_id}", response_model=ProjectDetailOut)
def remove_project_link(project_id: UUID, link_id: UUID, principal=Depends(require("plant:write")),
                        now: datetime = Depends(get_projects_now)) -> ProjectDetailOut:
    with _db(principal, "plant:write") as s:
        repo = _repo()
        if not repo.remove_link(s, project_id, link_id):
            raise HTTPException(404, "Link not found")
        return detail_out(s, repo.get(s, project_id), _today(now))


@router.post("/projects/{project_id}/milestones", response_model=ProjectDetailOut, status_code=201)
def add_project_milestone(project_id: UUID, body: ProjectMilestoneIn, principal=Depends(require("plant:write")),
                          now: datetime = Depends(get_projects_now)) -> ProjectDetailOut:
    with _db(principal, "plant:write") as s:
        repo = _repo()
        repo.add_milestone(s, project_id, body.title, body.due_date)
        return detail_out(s, repo.get(s, project_id), _today(now))


@router.put("/project-milestones/{milestone_id}", response_model=ProjectDetailOut)
def update_project_milestone(milestone_id: UUID, body: ProjectMilestonePatch,
                             principal=Depends(require("plant:write")),
                             now: datetime = Depends(get_projects_now)) -> ProjectDetailOut:
    fields = body.model_dump(exclude_unset=True)
    if "title" in fields and fields["title"] is None or "due_date" in fields and fields["due_date"] is None:
        raise HTTPException(422, "title and due_date cannot be cleared")
    with _db(principal, "plant:write") as s:
        repo = _repo()
        m = repo.update_milestone(s, milestone_id, **fields)
        return detail_out(s, repo.get(s, m.project_id), _today(now))


@router.delete("/project-milestones/{milestone_id}", response_model=ProjectDetailOut)
def delete_project_milestone(milestone_id: UUID, principal=Depends(require("plant:write")),
                             now: datetime = Depends(get_projects_now)) -> ProjectDetailOut:
    with _db(principal, "plant:write") as s:
        from sqlalchemy import text
        repo = _repo()
        row = s.conn.execute(text("select project_id from project_milestone where id = :id"),
                             {"id": milestone_id}).first()
        if row is None or not repo.delete_milestone(s, milestone_id):
            raise HTTPException(404, "Milestone not found")
        return detail_out(s, repo.get(s, row.project_id), _today(now))


@router.post("/projects/{project_id}/updates", response_model=ProjectDetailOut, status_code=201)
def add_project_update(project_id: UUID, body: ProjectUpdateIn, principal=Depends(require("plant:write")),
                       now: datetime = Depends(get_projects_now)) -> ProjectDetailOut:
    """A person saves a note, or a summary / next steps that an AI drafted (flagged ai_drafted)."""
    if body.ai_drafted and body.kind == "note":
        raise HTTPException(422, "an AI draft is saved as a summary or next steps")
    with _db(principal, "plant:write") as s:
        repo = _repo()
        repo.add_update(s, project_id, body.kind, body.body, ai_drafted=body.ai_drafted, ai_model=body.ai_model)
        return detail_out(s, repo.get(s, project_id), _today(now))


# Old names kept for importers (OpenAPI names are prefixed to avoid collisions with line_hub).
ProjectIn = EngProjectIn
ProjectOut = EngProjectOut
