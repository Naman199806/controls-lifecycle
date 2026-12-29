"""Tickets you can run a shift on (brief 237): saved views, bulk changes with one undo, and my @mentions.

GET    /plants/{plant_id}/ticket-views           my views and my team's
POST   /plants/{plant_id}/ticket-views           save a view (saving under the same name replaces it)
GET    /ticket-views/{view_id}                   the view behind a shared link
DELETE /ticket-views/{view_id}                   my own view (admins: any)
GET    /plants/{plant_id}/ticket-list-extras     per ticket: the department SLA timer and the linked stop, cursor paged
POST   /plants/{plant_id}/ticket-batches         one bulk change on up to 200 tickets (assign, label, due, status, priority, project)
POST   /plants/{plant_id}/ticket-batches/preview  the same change as a dry run: each ticket before and after, or why it is skipped
POST   /ticket-batches/{batch_id}/undo           put that batch back, once
GET    /me/ticket-mentions                       comments that @named me (Me › Alerts)

Which tickets anyone sees stays with ticket row-level security: a view never widens it. Read-only toward the plant.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..core.people import require_members
from ..core.permissions import PermissionResolver, forbidden, get_permission_resolver
from ..db import tenant_db
from ..deps import require
from .tickets import CloseReason, PersonIn, Status, WaitReason, _check_labels

router = APIRouter(tags=["ticket-views"])
#: The matrix action (brief 206) each bulk change needs.
NEEDS = {"assign": "tickets.assign", "status": "tickets.close", "label": "tickets.create", "due": "tickets.create", "project": "projects.edit",
         "priority": "tickets.create"}


class TicketViewIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    scope: Literal["personal", "team"] = "personal"
    team_id: Optional[UUID] = None
    config: dict[str, Any] = Field(description="Filters, sort and columns, as the web keeps them")


class TicketViewOut(BaseModel):
    id: UUID
    plant_id: UUID
    name: str
    scope: Literal["personal", "team"]
    team_id: Optional[UUID]
    mine: bool
    config: dict[str, Any]


class TicketExtraOut(BaseModel):
    ticket_id: UUID
    sla_due_at: Optional[datetime]
    stop_label: Optional[str]
    stop_href: Optional[str]


class TicketExtrasOut(BaseModel):
    items: list[TicketExtraOut]
    next_cursor: Optional[UUID]


class TicketBatchIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    ticket_ids: list[UUID] = Field(min_length=1, max_length=200)
    action: Literal["assign", "label", "due", "project", "status", "priority"]
    priority: Optional[Literal["urgent", "high", "normal", "low"]] = None
    assignee: Optional[PersonIn] = None
    label: Optional[str] = Field(default=None, max_length=30)
    due_on: Optional[date] = None
    project_id: Optional[UUID] = None
    status: Optional[Status] = None
    wait_reason: Optional[WaitReason] = None
    close_reason: Optional[CloseReason] = None


class TicketSkippedOut(BaseModel):
    ticket_id: UUID
    message: str


class TicketBatchOut(BaseModel):
    batch_id: UUID
    changed: int
    skipped: list[TicketSkippedOut]


class TicketBatchPreviewRowOut(BaseModel):
    ticket_id: UUID
    number: int
    title: str
    before: dict[str, Any]
    after: dict[str, Any]


class TicketBatchPreviewOut(BaseModel):
    changed: int
    items: list[TicketBatchPreviewRowOut]
    skipped: list[TicketSkippedOut]


class TicketUndoIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)


class TicketMentionOut(BaseModel):
    id: UUID = Field(description="The comment")
    ticket_id: UUID
    number: int
    title: str
    by_name: str
    created_at: datetime


def _repo():
    from store import ticket_views

    return ticket_views


@contextmanager
def _db(principal: Any, scope: str) -> Iterator[Any]:
    if not principal.has_scope(scope):
        raise HTTPException(403, f"Missing scope: {scope}")
    if principal.user_id is None:
        raise HTTPException(403, "This is for signed-in people.")
    with tenant_db(principal) as s:
        yield s


def _value(body: TicketBatchIn) -> dict[str, Any]:
    who = body.assignee
    return {"assignee": (who.user_id, who.name.strip()) if who else None, "label": body.label, "due_on": body.due_on,
            "project_id": body.project_id, "status": body.status, "wait_reason": body.wait_reason, "close_reason": body.close_reason,
            "priority": body.priority}


def _view(v: dict[str, Any]) -> TicketViewOut:
    return TicketViewOut(**{k: v[k] for k in TicketViewOut.model_fields})


@router.get("/plants/{plant_id}/ticket-views", response_model=list[TicketViewOut])
def list_views(plant_id: UUID, principal=Depends(require("plant:read"))) -> list[TicketViewOut]:
    with _db(principal, "plant:read") as s:
        return [_view(v) for v in _repo().list_views(s, plant_id)]


@router.post("/plants/{plant_id}/ticket-views", response_model=TicketViewOut, status_code=201)
def save_view(plant_id: UUID, body: TicketViewIn, principal=Depends(require("plant:write"))) -> TicketViewOut:
    with _db(principal, "plant:write") as s:
        return _view(_repo().save_view(s, plant_id, name=body.name, scope=body.scope, config=body.config, team_id=body.team_id))


@router.get("/ticket-views/{view_id}", response_model=TicketViewOut)
def get_view(view_id: UUID, principal=Depends(require("plant:read"))) -> TicketViewOut:
    with _db(principal, "plant:read") as s:
        return _view(_repo().get_view(s, view_id))


@router.delete("/ticket-views/{view_id}", status_code=204)
def delete_view(view_id: UUID, principal=Depends(require("plant:write"))) -> None:
    with _db(principal, "plant:write") as s:
        _repo().delete_view(s, view_id)


@router.get("/plants/{plant_id}/ticket-list-extras", response_model=TicketExtrasOut)
def list_extras(plant_id: UUID, cursor: Optional[UUID] = None, limit: int = Query(default=200, ge=1, le=500),
                principal=Depends(require("plant:read"))) -> TicketExtrasOut:
    with _db(principal, "plant:read") as s:
        got = _repo().list_extras(s, plant_id, after=cursor, limit=limit)
    return TicketExtrasOut(items=[TicketExtraOut(**x) for x in got], next_cursor=got[-1]["ticket_id"] if len(got) == limit else None)


@router.post("/plants/{plant_id}/ticket-batches", response_model=TicketBatchOut, status_code=201)
def run_batch(plant_id: UUID, body: TicketBatchIn, principal=Depends(require("plant:write")),
              resolver: PermissionResolver = Depends(get_permission_resolver)) -> TicketBatchOut:
    who = body.assignee
    value = _value(body)
    if not resolver.allowed(principal, NEEDS[body.action]):
        raise forbidden(NEEDS[body.action])
    with _db(principal, "plant:write") as s:
        if who is not None:
            require_members(s, [who.user_id])
        if body.action == "label":
            _check_labels(s, principal, resolver, [body.label or ""], plant_id=plant_id)
        return TicketBatchOut(**_repo().run_batch(s, plant_id, (UUID(str(principal.user_id)), body.your_name.strip()), body.ticket_ids,
                                            body.action, value))


@router.post("/plants/{plant_id}/ticket-batches/preview", response_model=TicketBatchPreviewOut)
def preview_batch(plant_id: UUID, body: TicketBatchIn, principal=Depends(require("plant:write")),
                  resolver: PermissionResolver = Depends(get_permission_resolver)) -> TicketBatchPreviewOut:
    """Writes nothing: the real batch runs inside a savepoint that is rolled back, so what you see is what Apply does."""
    if not resolver.allowed(principal, NEEDS[body.action]):
        raise forbidden(NEEDS[body.action])
    with _db(principal, "plant:write") as s:
        if body.assignee is not None:
            require_members(s, [body.assignee.user_id])
        got = _repo().preview_batch(s, plant_id, (UUID(str(principal.user_id)), body.your_name.strip()), body.ticket_ids, body.action, _value(body))
    return TicketBatchPreviewOut(changed=got["changed"], items=[TicketBatchPreviewRowOut(**i) for i in got["items"]],
                            skipped=[TicketSkippedOut(**x) for x in got["skipped"]])


@router.post("/ticket-batches/{batch_id}/undo", response_model=TicketBatchOut)
def undo_batch(batch_id: UUID, body: TicketUndoIn, principal=Depends(require("plant:write"))) -> TicketBatchOut:
    with _db(principal, "plant:write") as s:
        return TicketBatchOut(**_repo().undo_batch(s, batch_id, (UUID(str(principal.user_id)), body.your_name.strip())))


@router.get("/me/ticket-mentions", response_model=list[TicketMentionOut])
def my_mentions(limit: int = Query(default=50, ge=1, le=200), principal=Depends(require("plant:read"))) -> list[TicketMentionOut]:
    with _db(principal, "plant:read") as s:
        return [TicketMentionOut(**m) for m in _repo().my_mentions(s, limit=limit)]
