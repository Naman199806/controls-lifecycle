"""Department front doors (brief 227): each core department's own work types and queue. Every request is a ticket.

GET  /department-work/kinds                              the request kinds, their forms, teams and SLAs
GET  /departments/{key}/work?plant_id=                   open work, oldest first, with ages and SLA breaches (cursor paged)
GET  /departments/{key}/work-counts?plant_id=&since=     opened, closed, open, breached and tagged stop minutes
POST /plants/{plant_id}/department-work                  make a request (short form per kind)
GET  /department-work/{ticket_id}                        one request with its approval and, for an idea, what came of it
POST /department-work/{ticket_id}/decisions              Quality or Production answers an engineering change
POST /department-work/{ticket_id}/ppap-status            move a PPAP item
POST /department-work/{ticket_id}/project                turn an idea into a project; the author stays credited
POST /plants/{plant_id}/department-work/escalate         escalate tickets that breached their SLA twice (idempotent)
GET  /plants/{plant_id}/stop-causes                      unplanned stops with minutes and tagged cause
PUT  /stops/{stop_id}/cause                              tag a stop as caused by quality, controls or process

The rules live in ``store.department_work``. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..core.permissions import require_permission
from ..db import tenant_db
from ..deps import require
from .tickets import PersonIn, TicketOut, ticket_out

router = APIRouter(tags=["department-work"])
PAGE = 50

KindKey = Literal["eng_change", "standard_work", "cycle_time_study", "ci_idea", "kaizen", "a3", "npi_issue", "ppap_item",
                  "gate_review", "escalation"]
DepartmentKey = Literal["plant_leadership", "production", "maintenance", "quality", "controls", "process_engineering",
                        "continuous_improvement", "npi"]
CauseKey = Literal["quality", "controls", "process_engineering"]


class DepartmentFieldOut(BaseModel):
    key: str
    label: str
    required: bool
    type: str
    choices: list[str]


class DepartmentKindOut(BaseModel):
    key: str
    label: str
    department_key: str
    team: str
    sla_hours: int
    fields: list[DepartmentFieldOut]


class DepartmentKindsOut(BaseModel):
    departments: dict[str, str]
    kinds: list[DepartmentKindOut]
    existing_kinds: dict[str, str] = Field(description="Ticket kinds from before brief 227 and their department")


class DepartmentItemOut(BaseModel):
    ticket: TicketOut
    kind_key: str
    department_key: str
    details: dict[str, str]
    sla_due_at: datetime
    breaches: int
    age_hours: int
    source_ticket_id: Optional[UUID]
    project_id: Optional[UUID]
    author_name: str


class DepartmentQueueOut(BaseModel):
    items: list[DepartmentItemOut]
    next_cursor: Optional[str]


class ApprovalTeamOut(BaseModel):
    team_id: UUID
    name: str
    state: str
    by_name: Optional[str]
    comment: Optional[str]


class DepartmentApprovalOut(BaseModel):
    state: str
    pending: list[str]
    source: str
    teams: list[ApprovalTeamOut]


class IdeaOutcomeOut(BaseModel):
    project_id: UUID
    project_status: str
    state: str = Field(description="verified, or no_data until the finished project has a measured result")
    minutes_per_month: Optional[float]
    savings_per_month: Optional[float]


class DepartmentRequestOut(DepartmentItemOut):
    approval: Optional[DepartmentApprovalOut]
    outcome: Optional[IdeaOutcomeOut]


class WorkCountsOut(BaseModel):
    department_key: str
    opened: int
    closed: int
    open: int
    breached: int
    by_kind: dict[str, int]
    cause_minutes: float


class StopPartOut(BaseModel):
    stop_id: UUID
    segment: int
    started_at: datetime
    line_name: str
    machine_name: Optional[str]
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    reason: Optional[str]
    minutes: float
    department_key: Optional[str]


class DepartmentRequestIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    kind_key: KindKey
    form: dict[str, str] = Field(default_factory=dict, max_length=10)
    owner: Optional[PersonIn] = None
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    source_ticket_id: Optional[UUID] = None


class DepartmentDecisionIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    team_id: UUID
    decision: Literal["approve", "reject", "changes"]
    comment: str = Field(default="", max_length=1000)


class PpapStatusIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    status: Literal["not_started", "in_progress", "submitted", "approved", "rejected"]


class IdeaProjectIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    line_id: Optional[UUID] = None


class YourNameIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)


class StopCauseIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    department_key: Optional[CauseKey] = Field(default=None, description="null clears the tag")
    segment: int = Field(default=0, ge=0, le=1)


def _repo():
    from store import department_work

    return department_work


@contextmanager
def _db(principal: Any, scope: str) -> Iterator[Any]:
    if not principal.has_scope(scope):
        raise HTTPException(403, f"Missing scope: {scope}")
    with tenant_db(principal) as s:
        yield s


def _by(principal: Any, name: str) -> tuple[UUID, str]:
    return UUID(str(principal.user_id)), name.strip()


def _item(d: dict[str, Any]) -> dict[str, Any]:
    return {**{k: d[k] for k in DepartmentItemOut.model_fields if k != "ticket"}, "ticket": ticket_out(d["ticket"])}


def request_out(d: dict[str, Any]) -> DepartmentRequestOut:
    return DepartmentRequestOut(**_item(d), approval=d["approval"], outcome=d["outcome"])


@router.get("/department-work/kinds", response_model=DepartmentKindsOut)
def list_kinds(principal=Depends(require("plant:read"))) -> DepartmentKindsOut:
    repo = _repo()
    return DepartmentKindsOut(departments=repo.DEPARTMENTS, existing_kinds=repo.EXISTING_KIND_DEPARTMENT, kinds=[
        DepartmentKindOut(key=k.key, label=k.label, department_key=k.department_key, team=k.team, sla_hours=k.sla_hours,
                          fields=[DepartmentFieldOut(key=f.key, label=f.label, required=f.required, type=f.type,
                                                     choices=list(f.choices)) for f in k.fields])
        for k in repo.KINDS.values()])


@router.get("/departments/{department_key}/work", response_model=DepartmentQueueOut)
def department_queue(department_key: DepartmentKey, plant_id: UUID, cursor: Optional[str] = None,
                     limit: int = Query(default=PAGE, ge=1, le=200), principal=Depends(require("plant:read"))) -> DepartmentQueueOut:
    with _db(principal, "plant:read") as s:
        page = _repo().queue(s, department_key, plant_id, cursor=cursor, limit=limit)
        return DepartmentQueueOut(items=[DepartmentItemOut(**_item(d)) for d in page.items], next_cursor=page.next_cursor)


@router.get("/departments/{department_key}/work-counts", response_model=WorkCountsOut)
def department_counts(department_key: DepartmentKey, plant_id: UUID, since: Optional[datetime] = None,
                      principal=Depends(require("plant:read"))) -> WorkCountsOut:
    start = since or datetime.now(timezone.utc) - timedelta(weeks=4)
    start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
    with _db(principal, "plant:read") as s:
        return WorkCountsOut(**_repo().work_counts(s, department_key, plant_id, start))


@router.post("/plants/{plant_id}/department-work", response_model=DepartmentRequestOut, status_code=201)
def create_request(plant_id: UUID, body: DepartmentRequestIn, principal=Depends(require_permission("tickets.create"))) -> DepartmentRequestOut:
    with _db(principal, "plant:write") as s:
        owner = (body.owner.user_id, body.owner.name.strip()) if body.owner else None
        return request_out(_repo().create(s, plant_id, body.kind_key, body.form, _by(principal, body.your_name), owner=owner,
                                          line_id=body.line_id, machine_id=body.machine_id,
                                          source_ticket_id=body.source_ticket_id))


@router.get("/department-work/{ticket_id}", response_model=DepartmentRequestOut)
def get_request(ticket_id: UUID, principal=Depends(require("plant:read"))) -> DepartmentRequestOut:
    with _db(principal, "plant:read") as s:
        return request_out(_repo().get(s, ticket_id))


@router.post("/department-work/{ticket_id}/decisions", response_model=DepartmentRequestOut, status_code=201)
def decide(ticket_id: UUID, body: DepartmentDecisionIn, principal=Depends(require_permission("tickets.comment"))) -> DepartmentRequestOut:
    with _db(principal, "plant:write") as s:
        return request_out(_repo().decide(s, ticket_id, body.team_id, body.decision, _by(principal, body.your_name),
                                          comment=body.comment))


@router.post("/department-work/{ticket_id}/ppap-status", response_model=DepartmentRequestOut)
def ppap_status(ticket_id: UUID, body: PpapStatusIn, principal=Depends(require_permission("tickets.comment"))) -> DepartmentRequestOut:
    with _db(principal, "plant:write") as s:
        return request_out(_repo().set_ppap_status(s, ticket_id, body.status, _by(principal, body.your_name)))


@router.post("/department-work/{ticket_id}/project", response_model=DepartmentRequestOut)
def idea_to_project(ticket_id: UUID, body: IdeaProjectIn, principal=Depends(require_permission("projects.edit"))) -> DepartmentRequestOut:
    with _db(principal, "plant:write") as s:
        return request_out(_repo().idea_to_project(s, ticket_id, _by(principal, body.your_name), line_id=body.line_id))


@router.post("/plants/{plant_id}/department-work/escalate", response_model=DepartmentQueueOut)
def escalate(plant_id: UUID, body: YourNameIn, principal=Depends(require_permission("tickets.create"))) -> DepartmentQueueOut:
    with _db(principal, "plant:write") as s:
        made = _repo().escalate_due(s, plant_id, _by(principal, body.your_name))
        return DepartmentQueueOut(items=[DepartmentItemOut(**_item(d)) for d in made], next_cursor=None)


@router.get("/plants/{plant_id}/stop-causes", response_model=list[StopPartOut])
def list_stop_causes(plant_id: UUID, days: int = Query(default=28, ge=1, le=366), limit: int = Query(default=PAGE, ge=1, le=200),
                     principal=Depends(require("plant:read"))) -> list[StopPartOut]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with _db(principal, "plant:read") as s:
        return [StopPartOut(**p) for p in _repo().stops(s, plant_id, since=since, limit=limit)]


@router.put("/stops/{stop_id}/cause", status_code=204)
def tag_stop(stop_id: UUID, body: StopCauseIn, principal=Depends(require_permission("tickets.create"))) -> None:
    with _db(principal, "plant:write") as s:
        _repo().tag_stop(s, stop_id, body.department_key, _by(principal, body.your_name), segment=body.segment)
