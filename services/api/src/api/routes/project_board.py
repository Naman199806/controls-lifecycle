"""Project board: items, views, fields and status posts inside an engineering project (brief 201).

Extends the brief 124 project routes (they are not replaced).

GET    /projects/{id}/board                 goal, board config (statuses, WIP, custom fields, scope), items, views, posts
PUT    /projects/{id}/board                 replace the config (and the goal)
POST   /projects/{id}/items                 add a draft (title only) or a ticket (ticket_id)
POST   /projects/{id}/items/tickets         bulk add tickets (a filter's result); ones already there are skipped
PUT    /project-items/{id}                  change fields (status goes through /move)
POST   /project-items/{id}/move             to a status, ahead of another item or last
DELETE /project-items/{id}
POST   /projects/{id}/views                 save a named view (board | table | timeline)
PUT    /project-views/{id}                  rename or change its filters, grouping, sort
DELETE /project-views/{id}
POST   /projects/{id}/status-posts          the owner's update: on track / at risk / off track + a note
GET    /tickets/{id}/projects               the project(s) a ticket is in and its status in each

Visible to everyone in the plant like tickets; changing needs plant:write. Read-only toward the plant: nothing here
writes to a PLC, MES or CMMS. There is no LLM here; progress and risk are computed by the screens from these rows.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["project-board"])
Layout = Literal["board", "table", "timeline"]
Health = Literal["on_track", "at_risk", "off_track"]
Priority = Literal["urgent", "high", "normal", "low"]


def _repo():
    from store import project_board  # not re-exported by store/__init__ yet (see PR notes)

    return project_board


@contextmanager
def _db(principal: Any, scope: str) -> Iterator[Any]:
    if not principal.has_scope(scope):
        raise HTTPException(403, f"Missing scope: {scope}")
    with tenant_db(principal) as s:
        yield s


class StatusDef(BaseModel):
    key: str = Field(min_length=1, max_length=40)
    label: str = Field(min_length=1, max_length=40)
    wip: Optional[int] = Field(default=None, ge=1, le=999)
    done: bool = False


class FieldDef(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=60)
    type: Literal["text", "number", "select", "date", "cost"]
    options: list[str] = Field(default_factory=list, max_length=30)


class Window(BaseModel):
    start: date
    end: date
    label: str = Field(default="Shutdown", min_length=1, max_length=60)


class BoardConfig(BaseModel):
    statuses: list[StatusDef] = Field(min_length=1, max_length=12)
    fields: list[FieldDef] = Field(default_factory=list, max_length=20)
    template: str = Field(default="blank", min_length=1, max_length=40)
    scope: Literal["line", "plant"] = "line"
    line_ids: list[UUID] = Field(default_factory=list, max_length=50)
    windows: list[Window] = Field(default_factory=list, max_length=20)


class BoardIn(BaseModel):
    board: BoardConfig
    goal: Optional[str] = Field(default=None, max_length=1000)


class ItemIn(BaseModel):
    title: str = Field(default="", max_length=200)
    ticket_id: Optional[UUID] = None
    status: Optional[str] = Field(default=None, max_length=40)
    owner_name: Optional[str] = Field(default=None, max_length=120)
    assignee_name: Optional[str] = Field(default=None, max_length=120)
    team: str = Field(default="", max_length=80)
    kind: str = Field(default="task", max_length=40)
    priority: Priority = "normal"
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    start_on: Optional[date] = None
    due_on: Optional[date] = None
    milestone_id: Optional[UUID] = None
    estimate_h: Optional[float] = Field(default=None, ge=0)
    cost: Optional[float] = Field(default=None, ge=0)
    custom: dict[str, Any] = Field(default_factory=dict)


class ItemPatch(BaseModel):
    """Only the fields sent change; null clears the optional ones."""
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    owner_name: Optional[str] = Field(default=None, max_length=120)
    assignee_name: Optional[str] = Field(default=None, max_length=120)
    team: Optional[str] = Field(default=None, max_length=80)
    kind: Optional[str] = Field(default=None, min_length=1, max_length=40)
    priority: Optional[Priority] = None
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    start_on: Optional[date] = None
    due_on: Optional[date] = None
    milestone_id: Optional[UUID] = None
    estimate_h: Optional[float] = Field(default=None, ge=0)
    cost: Optional[float] = Field(default=None, ge=0)
    custom: Optional[dict[str, Any]] = None


class BulkTicketsIn(BaseModel):
    ticket_ids: list[UUID] = Field(min_length=1, max_length=200)
    status: Optional[str] = Field(default=None, max_length=40)


class MoveIn(BaseModel):
    status: str = Field(min_length=1, max_length=40)
    before_id: Optional[UUID] = None


class ViewIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    layout: Layout
    config: dict[str, Any] = Field(default_factory=dict)


class ViewPatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    config: Optional[dict[str, Any]] = None


class PostIn(BaseModel):
    health: Health
    note: str = Field(default="", max_length=2000)
    author_name: str = Field(min_length=1, max_length=120)


class ItemOut(BaseModel):
    id: UUID
    project_id: UUID
    ticket_id: Optional[UUID]
    title: str
    status: str
    owner_name: Optional[str]
    assignee_name: Optional[str]
    team: str
    kind: str
    priority: Priority
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    start_on: Optional[date]
    due_on: Optional[date]
    milestone_id: Optional[UUID]
    estimate_h: Optional[float]
    cost: Optional[float]
    custom: dict[str, Any]
    position: float


class ViewOut(BaseModel):
    id: UUID
    name: str
    layout: Layout
    config: dict[str, Any]
    position: int


class PostOut(BaseModel):
    id: UUID
    health: Health
    note: str
    author_name: str
    created_at: datetime


class BoardOut(BaseModel):
    project_id: UUID
    goal: str
    board: BoardConfig
    items: list[ItemOut]
    views: list[ViewOut]
    posts: list[PostOut]


class TicketProjectOut(BaseModel):
    project_id: UUID
    title: str
    status: str
    status_label: str


def _f(v: Any) -> Optional[float]:
    return None if v is None else float(v)


def item_out(i: Any) -> ItemOut:
    return ItemOut(id=i.id, project_id=i.project_id, ticket_id=i.ticket_id, title=i.title, status=i.status,
                   owner_name=i.owner_name, assignee_name=i.assignee_name, team=i.team, kind=i.kind, priority=i.priority,
                   line_id=i.line_id, machine_id=i.machine_id, start_on=i.start_on, due_on=i.due_on,
                   milestone_id=i.milestone_id, estimate_h=_f(i.estimate_h), cost=_f(i.cost), custom=i.custom,
                   position=i.position)


def _view_out(v: Any) -> ViewOut:
    return ViewOut(id=v.id, name=v.name, layout=v.layout, config=v.config, position=v.position)


def _post_out(p: Any) -> PostOut:
    return PostOut(id=p.id, health=p.health, note=p.note, author_name=p.author_name, created_at=p.created_at)


def board_out(s: Any, project_id: UUID) -> BoardOut:
    repo = _repo()
    return BoardOut(project_id=project_id, goal=repo.get_goal(s, project_id),
                    board=BoardConfig.model_validate(repo.get_board(s, project_id)),
                    items=[item_out(i) for i in repo.list_items(s, project_id)],
                    views=[_view_out(v) for v in repo.list_views(s, project_id)],
                    posts=[_post_out(p) for p in repo.list_posts(s, project_id)])


@router.get("/projects/{project_id}/board", response_model=BoardOut)
def get_board(project_id: UUID, principal=Depends(require("plant:read"))) -> BoardOut:
    with _db(principal, "plant:read") as s:
        return board_out(s, project_id)


@router.put("/projects/{project_id}/board", response_model=BoardOut)
def put_board(project_id: UUID, body: BoardIn, principal=Depends(require("plant:write"))) -> BoardOut:
    with _db(principal, "plant:write") as s:
        kw = {} if body.goal is None else {"goal": body.goal}
        _repo().set_board(s, project_id, body.board.model_dump(mode="json"), **kw)
        return board_out(s, project_id)


@router.post("/projects/{project_id}/items", response_model=ItemOut, status_code=201)
def add_item(project_id: UUID, body: ItemIn, principal=Depends(require("plant:write"))) -> ItemOut:
    if not body.title.strip() and body.ticket_id is None:
        raise HTTPException(422, "An item needs a title, or a ticket")
    with _db(principal, "plant:write") as s:
        return item_out(_repo().add_item(s, project_id, **body.model_dump()))


@router.post("/projects/{project_id}/items/tickets", response_model=list[ItemOut], status_code=201)
def add_tickets(project_id: UUID, body: BulkTicketsIn, principal=Depends(require("plant:write"))) -> list[ItemOut]:
    with _db(principal, "plant:write") as s:
        return [item_out(i) for i in _repo().add_tickets(s, project_id, body.ticket_ids, status=body.status)]


@router.put("/project-items/{item_id}", response_model=ItemOut)
def update_item(item_id: UUID, body: ItemPatch, principal=Depends(require("plant:write"))) -> ItemOut:
    fields = body.model_dump(exclude_unset=True)
    for required in ("title", "kind", "priority", "team"):
        if required in fields and fields[required] is None:
            raise HTTPException(422, f"{required} cannot be cleared")
    with _db(principal, "plant:write") as s:
        return item_out(_repo().update_item(s, item_id, **fields))


@router.post("/project-items/{item_id}/move", response_model=ItemOut)
def move_item(item_id: UUID, body: MoveIn, principal=Depends(require("plant:write"))) -> ItemOut:
    with _db(principal, "plant:write") as s:
        return item_out(_repo().move_item(s, item_id, body.status, before_id=body.before_id))


@router.delete("/project-items/{item_id}", status_code=204)
def delete_item(item_id: UUID, principal=Depends(require("plant:write"))) -> None:
    with _db(principal, "plant:write") as s:
        _repo().delete_item(s, item_id)


@router.post("/projects/{project_id}/views", response_model=ViewOut, status_code=201)
def create_view(project_id: UUID, body: ViewIn, principal=Depends(require("plant:write"))) -> ViewOut:
    with _db(principal, "plant:write") as s:
        return _view_out(_repo().create_view(s, project_id, name=body.name, layout=body.layout, config=body.config))


@router.put("/project-views/{view_id}", response_model=ViewOut)
def update_view(view_id: UUID, body: ViewPatch, principal=Depends(require("plant:write"))) -> ViewOut:
    fields = body.model_dump(exclude_unset=True)
    if any(v is None for v in fields.values()):
        raise HTTPException(422, "name and config cannot be cleared")
    with _db(principal, "plant:write") as s:
        return _view_out(_repo().update_view(s, view_id, **fields))


@router.delete("/project-views/{view_id}", status_code=204)
def delete_view(view_id: UUID, principal=Depends(require("plant:write"))) -> None:
    with _db(principal, "plant:write") as s:
        repo = _repo()
        repo.get_view(s, view_id)
        repo.delete_view(s, view_id)


@router.post("/projects/{project_id}/status-posts", response_model=PostOut, status_code=201)
def add_post(project_id: UUID, body: PostIn, principal=Depends(require("plant:write"))) -> PostOut:
    with _db(principal, "plant:write") as s:
        return _post_out(_repo().add_post(s, project_id, health=body.health, note=body.note, author_name=body.author_name))


@router.get("/tickets/{ticket_id}/projects", response_model=list[TicketProjectOut])
def ticket_projects(ticket_id: UUID, principal=Depends(require("plant:read"))) -> list[TicketProjectOut]:
    with _db(principal, "plant:read") as s:
        return [TicketProjectOut(project_id=p, title=t, status=st, status_label=lb)
                for p, t, st, lb in _repo().items_for_ticket(s, ticket_id)]
