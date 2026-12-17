"""Project health from facts and the weekly update (brief 238).

GET  /project-health?ids=a&ids=b            health and its written reason, next milestone and KPI movement per project
GET  /projects/{id}/weekly-update           this week's update, drafted from last week's facts if missing
PUT  /projects/{id}/weekly-update           the owner's edit before it posts
POST /projects/{id}/weekly-update/post      post it as the project's status update

Health is a fixed rule (``rules.project_health``) and is never stored. The draft is a template filled with numbers: no
model writes it. Read-only toward the plant.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from rules import project_health as H
from rules.kpi_library import get_def

from ..core.permissions import require_permission
from ..deps import require
from .projects import _db, get_projects_now

router = APIRouter(tags=["project-health"])
HealthValue = Literal["on_track", "at_risk", "off_track"]


def _repo():
    from store import project_health

    return project_health


class HealthReasonOut(BaseModel):
    level: HealthValue
    text: str


class HealthMilestoneOut(BaseModel):
    title: str
    due_date: date


class HealthKpiOut(BaseModel):
    label: str
    unit: str
    previous: float
    latest: float


class ProjectHealthOut(BaseModel):
    project_id: UUID
    health: Optional[HealthValue]
    reason: str
    reasons: list[HealthReasonOut]
    next_milestone: Optional[HealthMilestoneOut]
    kpi: Optional[HealthKpiOut] = Field(description="Null when there is no data yet")


class ProjectHealthListOut(BaseModel):
    items: list[ProjectHealthOut]


class WeeklyUpdateOut(BaseModel):
    week_start: date
    health: HealthValue
    body: str
    edited: bool
    posted_at: Optional[datetime]


class WeeklyUpdateEnvelope(BaseModel):
    update: Optional[WeeklyUpdateOut] = Field(description="Null when the project is not planned or running")


class WeeklyUpdateIn(BaseModel):
    week_start: date
    body: str = Field(min_length=1, max_length=H.MAX_DRAFT)
    health: HealthValue


class WeeklyUpdatePostIn(BaseModel):
    week_start: date
    author_name: str = Field(min_length=1, max_length=120)


def _update_out(u: Any) -> WeeklyUpdateOut:
    return WeeklyUpdateOut(week_start=u.week_start, health=u.health, body=u.body, edited=u.edited,
                           posted_at=u.posted_at)


@router.get("/project-health", response_model=ProjectHealthListOut)
def health(ids: list[UUID] = Query(default=[], max_length=200), principal=Depends(require("plant:read")),
           now: datetime = Depends(get_projects_now)) -> ProjectHealthListOut:
    today = now.astimezone(timezone.utc).date()
    with _db(principal, "plant:read") as s:
        got = _repo().facts(s, ids, H=H, kpi_def=get_def)
    out = []
    for pid, f in got.items():
        h = H.assess(today=today, **f["inputs"])
        nxt = next((m for m in f["inputs"]["milestones"] if m.done_on is None and m.due >= today), None)
        out.append(ProjectHealthOut(
            project_id=pid, health=h.health, reason=h.reason,
            reasons=[HealthReasonOut(level=r.level, text=r.text) for r in h.reasons],
            next_milestone=HealthMilestoneOut(title=nxt.title, due_date=nxt.due) if nxt else None,
            kpi=HealthKpiOut(**f["movement"]) if f["movement"] else None))
    return ProjectHealthListOut(items=out)


@router.get("/projects/{project_id}/weekly-update", response_model=WeeklyUpdateEnvelope)
def weekly_update(project_id: UUID, principal=Depends(require("plant:read")),
                  now: datetime = Depends(get_projects_now)) -> WeeklyUpdateEnvelope:
    from store import projects

    today = now.astimezone(timezone.utc).date()
    with _db(principal, "plant:read") as s:
        projects.get(s, project_id)                              # 404 for another company's project
        repo = _repo()
        u = (repo.ensure_draft(s, project_id, today, H=H, kpi_def=get_def) if principal.has_scope("plant:write")
             else repo.get_update(s, project_id, repo.week_of(today)))
        return WeeklyUpdateEnvelope(update=_update_out(u) if u else None)


@router.put("/projects/{project_id}/weekly-update", response_model=WeeklyUpdateOut)
def edit_weekly_update(project_id: UUID, body: WeeklyUpdateIn,
                       principal=Depends(require_permission("projects.edit"))) -> WeeklyUpdateOut:
    with _db(principal, "plant:write") as s:
        return _update_out(_repo().edit_draft(s, project_id, body.week_start, body=body.body, health=body.health))


@router.post("/projects/{project_id}/weekly-update/post", response_model=WeeklyUpdateOut)
def post_weekly_update(project_id: UUID, body: WeeklyUpdatePostIn,
                       principal=Depends(require_permission("projects.edit"))) -> WeeklyUpdateOut:
    if principal.kind == "service":
        raise HTTPException(403, "A person posts the update: sign in to post it.")
    with _db(principal, "plant:write") as s:
        return _update_out(_repo().post_draft(s, project_id, body.week_start, author_name=body.author_name))
