"""Tickets everyone can see (brief 195): one shared record per problem, with owner, assignees, comments and files.

GET    /plants/{plant_id}/tickets            list (open/closed tab, filters, search by #number), cursor paged
POST   /plants/{plant_id}/tickets            make a ticket (a title and an owner are required)
GET    /tickets/{id}                         one ticket with its timeline, files, links and followers
PATCH  /tickets/{id}                         title, description, kind, priority, due, team, labels, place, restricted, parts note
POST   /tickets/{id}/status                  new, todo, in_progress, waiting (+reason), done (+closed reason), verified
PUT    /tickets/{id}/assignees               who is doing the work (may be empty, may be several)
PUT    /tickets/{id}/owner                   who is accountable (never empty)
POST   /tickets/{id}/comments                a comment, with the files it carries
PATCH  /ticket-comments/{id}                 edit your own comment (shows "edited")
DELETE /ticket-comments/{id}                 delete your own comment inside 15 minutes; after that it is struck through
POST   /tickets/{id}/links, DELETE /tickets/{id}/links/{link_id}
POST   /tickets/{id}/attachments             record a file already in object storage (25 MB; never a public link)
PUT    /tickets/{id}/following               follow or stop following
GET    /ticket-notices, POST /ticket-notices/read    my in-app updates (nothing is sent by email or Teams from here)

Visible to everyone in the plant unless the ticket is Restricted (owner, assignees and admins only): that is row-level
security in the database (0074), so a restricted ticket is a plain 404 to anyone else. The rules live in ``store.tickets``.
Read-only toward PLCs, MES and CMMS. The router is not registered in api.main yet (lead-owned): see the PR's notes.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..core.people import members_among, require_members
from ..core.permissions import PermissionResolver, forbidden, get_permission_resolver
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["tickets"])
log = logging.getLogger("api.tickets")

Kind = Literal["work_order", "quality_hold", "rework", "controls_check", "follow_up", "improvement"]
Status = Literal["new", "todo", "in_progress", "waiting", "done", "verified"]
Priority = Literal["urgent", "high", "normal", "low"]
WaitReason = Literal["parts", "vendor", "approval"]
CloseReason = Literal["fixed", "not_a_problem", "duplicate", "wont_fix"]
LinkKind = Literal["blocks", "caused_by", "duplicate_of", "related"]
LinkTarget = Literal["ticket", "stop", "alarm", "work_order", "plc_change"]
PAGE = 50


# ---- schemas ----------------------------------------------------------------------------------------

class PersonIn(BaseModel):
    user_id: UUID
    name: str = Field(min_length=1, max_length=120)


class PersonOut(BaseModel):
    user_id: UUID
    name: str


class SourceIn(BaseModel):
    kind: Literal["stop", "fault", "machine", "manual", "alarm", "fix_check", "ask_the_line", "round"] = "manual"
    id: Optional[str] = Field(default=None, max_length=80)
    label: Optional[str] = Field(default=None, max_length=120)
    href: Optional[str] = Field(default=None, max_length=200, pattern=r"^/[^/]")


class TicketIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    your_name: str = Field(min_length=1, max_length=120, description="Shown on the timeline as who did it")
    owner: PersonIn = Field(description="Accountable. Required: the caller picks, or the machine/line owner is used")
    description: str = Field(default="", max_length=4000)
    kind: Kind = "work_order"
    priority: Priority = "normal"
    assignees: list[PersonIn] = Field(default_factory=list, max_length=20)
    team: str = Field(default="", max_length=80)
    labels: list[str] = Field(default_factory=list, max_length=12)
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    due_on: Optional[date] = None
    restricted: bool = False
    source: SourceIn = Field(default_factory=SourceIn)
    fault_code: Optional[str] = Field(default=None, max_length=80)
    stop_minutes: Optional[int] = Field(default=None, ge=0)
    cause: Optional[str] = Field(default=None, max_length=300, description="Only a cause cited on the source; never invented")
    cause_source: Optional[str] = Field(default=None, max_length=200)
    auto_route: bool = Field(default=True, description="With no team and no assignee given, the server routes it (brief 200) and stores the reason")


class TicketPatch(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    description: Optional[str] = Field(default=None, max_length=4000)
    kind: Optional[Kind] = None
    priority: Optional[Priority] = None
    due_on: Optional[date] = None
    clear_due: bool = False
    team: Optional[str] = Field(default=None, max_length=80)
    labels: Optional[list[str]] = Field(default=None, max_length=12)
    restricted: Optional[bool] = None
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    parts_note: Optional[str] = Field(default=None, max_length=1000)


class StatusIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    status: Status
    wait_reason: Optional[WaitReason] = None
    close_reason: Optional[CloseReason] = None
    duplicate_of: Optional[UUID] = None


class AssigneesIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    assignees: list[PersonIn] = Field(max_length=20)


class OwnerIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    owner: PersonIn


class CommentIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    text: str = Field(default="", max_length=4000)
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=10)
    people: list[PersonIn] = Field(default_factory=list, max_length=50, description="People an @Name in the text may mean")


class CommentEditIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class LinkIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    kind: LinkKind
    target: LinkTarget
    ref: str = Field(min_length=1, max_length=120)
    label: str = Field(min_length=1, max_length=200)
    href: Optional[str] = Field(default=None, max_length=300, pattern=r"^/[^/]")


class AttachmentIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=200)
    mime: str = Field(min_length=1, max_length=120)
    size_bytes: int = Field(gt=0, description="Over 25 MB is refused with TICKET_FILE_TOO_LARGE")
    storage_key: str = Field(min_length=1, max_length=400, description="tickets/<tenant id>/…; object storage, never a public link")
    preview_key: Optional[str] = Field(default=None, max_length=400, description="Phone-size copy of a picture; the original is kept")
    sample: bool = False


class FollowIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    follow: bool


class ReadIn(BaseModel):
    ticket_id: Optional[UUID] = None


class TicketOut(BaseModel):
    id: UUID
    plant_id: UUID
    number: int
    code: str = Field(description="#1042")
    title: str
    description: str
    kind: Kind
    status: Status
    priority: Priority
    owner: PersonOut
    assignees: list[PersonOut]
    team: str
    labels: list[str]
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    due_on: Optional[date]
    restricted: bool
    wait_reason: Optional[WaitReason]
    close_reason: Optional[CloseReason]
    duplicate_of: Optional[UUID]
    source: dict[str, Any]
    fault_code: Optional[str]
    stop_minutes: Optional[int]
    cause: Optional[str]
    cause_source: Optional[str]
    parts_note: str
    project_id: Optional[UUID] = Field(description="Filled in by projects (brief 201)")
    created_by_name: str
    created_at: datetime
    updated_at: datetime
    comment_count: int
    attachment_count: int
    team_id: Optional[UUID] = Field(default=None, description="The routed team (brief 200)")
    routing: Optional[dict[str, Any]] = Field(default=None, description="Why it landed on this team and person; computed on the server (brief 200, 203)")


class EventOut(BaseModel):
    id: UUID
    kind: str
    text: str
    body: Optional[str]
    by_name: str
    by_id: Optional[UUID] = Field(default=None, description="Who did it; null for the system (escalation) and guests")
    at: datetime
    edited_at: Optional[datetime]
    struck_at: Optional[datetime]
    attachment_ids: list[UUID]


class AttachmentOut(BaseModel):
    id: UUID
    event_id: Optional[UUID]
    name: str
    mime: str
    size_bytes: int
    sample: bool
    has_preview: bool
    created_by_name: str
    created_at: datetime


class LinkOut(BaseModel):
    id: UUID
    kind: LinkKind
    target: LinkTarget
    ref: str
    label: str
    href: Optional[str]


class SignoffOut(BaseModel):
    id: UUID
    team_id: UUID
    team_name: str
    label: str
    requested_at: datetime
    requested_by_id: Optional[UUID]
    requested_by_name: str
    done_at: Optional[datetime]
    done_by_id: Optional[UUID]
    done_by_name: Optional[str]


class TicketDetailOut(TicketOut):
    events: list[EventOut]
    attachments: list[AttachmentOut]
    links: list[LinkOut]
    followers: list[PersonOut]
    signoffs: list[SignoffOut] = Field(default_factory=list, description="Teams that must release it before it can close (brief 200)")


class TicketListOut(BaseModel):
    items: list[TicketOut]
    next_cursor: Optional[str]
    open: int
    closed: int


class NoticeOut(BaseModel):
    id: UUID
    ticket_id: UUID
    number: int
    code: str
    title: str
    text: str
    created_at: datetime
    read_at: Optional[datetime]


# ---- helpers ----------------------------------------------------------------------------------------

def _repo():
    from store import tickets

    return tickets


def _person(p: PersonIn) -> tuple[UUID, str]:
    return p.user_id, p.name.strip()


def _people(s: Any, ticket_id: UUID, ids: list[UUID]) -> None:
    """Brief 371: a new name on the ticket belongs to the company. An unknown ticket is refused first."""
    t = _repo().get(s, ticket_id)
    require_members(s, ids, keep=[t["owner_id"], *[a["user_id"] for a in t["assignees"]]])


def _known(s: Any, people: list[PersonIn]) -> list[tuple[UUID, str]]:
    """The people who may be @mentioned: anyone else in the list is left out, whoever they are."""
    if not people:
        return []
    got = members_among(s, {str(p.user_id) for p in people})
    return [_person(p) for p in people if str(p.user_id) in got]


def _by(principal: Any, name: str) -> tuple[UUID, str]:
    return UUID(str(principal.user_id)), name.strip()


def ticket_out(t: dict[str, Any]) -> TicketOut:
    """Store row -> API shape. Pure: tested without a database."""
    return TicketOut(
        **{k: t[k] for k in ("id", "plant_id", "number", "title", "description", "kind", "status", "priority", "team", "labels", "line_id",
                              "machine_id", "due_on", "restricted", "wait_reason", "close_reason", "duplicate_of", "source", "fault_code",
                              "stop_minutes", "cause", "cause_source", "parts_note", "project_id", "created_by_name", "created_at",
                              "updated_at", "comment_count", "attachment_count")},
        team_id=t.get("team_id"), routing=t.get("routing"),
        code=f"#{t['number']}", owner=PersonOut(user_id=t["owner_id"], name=t["owner_name"]),
        assignees=[PersonOut(user_id=a["user_id"], name=a["name"]) for a in t["assignees"]])


def detail_out(t: dict[str, Any]) -> TicketDetailOut:
    return TicketDetailOut(
        **ticket_out(t).model_dump(),
        events=[EventOut(**{k: e[k] for k in EventOut.model_fields if k != "by_id"}, by_id=e.get("by_user")) for e in t["events"]],
        attachments=[AttachmentOut(**{k: a[k] for k in AttachmentOut.model_fields}) for a in t["attachments"]],
        links=[LinkOut(**{k: x[k] for k in LinkOut.model_fields}) for x in t["links"]],
        followers=[PersonOut(user_id=f["user_id"], name=f["name"]) for f in t["followers"]],
        signoffs=[SignoffOut(**{k: x[k] for k in SignoffOut.model_fields}) for x in t.get("signoffs", [])])


@contextmanager
def _db(principal: Any, scope: str) -> Iterator[Any]:
    if not principal.has_scope(scope):
        raise HTTPException(403, f"Missing scope: {scope}")
    with tenant_db(principal) as s:
        yield s


def _check_labels(s: Any, principal: Any, resolver: PermissionResolver, labels: list[str], *,
                  plant_id: Optional[UUID] = None, ticket_id: Optional[UUID] = None) -> None:
    """Brief 222: anyone may use the plant's labels; a name the plant does not have yet needs tickets.create_label (206)."""
    if not labels or not _repo().unknown_labels(s, labels, plant_id=plant_id, ticket_id=ticket_id):
        return
    if not resolver.allowed(principal, "tickets.create_label"):
        raise forbidden("tickets.create_label")


# ---- routes -----------------------------------------------------------------------------------------

@router.get("/plants/{plant_id}/tickets", response_model=TicketListOut)
def list_tickets(plant_id: UUID, tab: Optional[Literal["open", "closed"]] = None, status: Optional[Status] = None,
                 kind: Optional[Kind] = None, owner_id: Optional[UUID] = None, assignee_id: Optional[UUID] = None,
                 team: Optional[str] = Query(default=None, max_length=80), label: Optional[str] = Query(default=None, max_length=30),
                 priority: Optional[Priority] = None, line_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
                 overdue_on: Optional[date] = Query(default=None, description="Today's plant day: only tickets due before it"),
                 following: bool = False, q: Optional[str] = Query(default=None, max_length=100),
                 cursor: Optional[str] = None, limit: int = Query(default=PAGE, ge=1, le=200),
                 principal=Depends(require("plant:read"))) -> TicketListOut:
    repo = _repo()
    with _db(principal, "plant:read") as s:
        page = repo.list_(s, plant_id, tab=tab, status=status, kind=kind, owner_id=owner_id, assignee_id=assignee_id, team=team,
                          label=label, priority=priority, line_id=line_id, machine_id=machine_id, overdue_on=overdue_on,
                          following=following, q=q, cursor=cursor, limit=limit)
        c = repo.counts(s, plant_id)
    return TicketListOut(items=[ticket_out(t) for t in page.items], next_cursor=page.next_cursor, open=c["open"], closed=c["closed"])


@router.post("/plants/{plant_id}/tickets", response_model=TicketDetailOut, status_code=201)
def create_ticket(plant_id: UUID, body: TicketIn, principal=Depends(require("plant:write")),
                  resolver: PermissionResolver = Depends(get_permission_resolver)) -> TicketDetailOut:
    src = body.source
    with _db(principal, "plant:write") as s:
        _check_labels(s, principal, resolver, body.labels, plant_id=plant_id)
        require_members(s, [body.owner.user_id, *[a.user_id for a in body.assignees]])
        t = _repo().create(
            s, plant_id, title=body.title, by=_by(principal, body.your_name), owner=_person(body.owner), description=body.description,
            kind=body.kind, priority=body.priority, assignees=[_person(a) for a in body.assignees], team=body.team, labels=body.labels,
            line_id=body.line_id, machine_id=body.machine_id, due_on=body.due_on, restricted=body.restricted,
            source=src.model_dump(exclude_none=True), source_label=src.label if src.kind != "manual" else None,
            fault_code=body.fault_code, stop_minutes=body.stop_minutes, cause=body.cause, cause_source=body.cause_source if body.cause else None)
        if body.auto_route and not body.team.strip() and not body.assignees:
            # Brief 203: the routing reason is computed and stored here, when the ticket is made, never trusted from the browser.
            from store import routing

            t = routing.route_ticket(s, t["id"], _by(principal, body.your_name))
    log.info("ticket_created", extra={"event": "ticket_created", "kind": body.kind})
    return detail_out(t)


@router.get("/tickets/{ticket_id}", response_model=TicketDetailOut)
def get_ticket(ticket_id: UUID, principal=Depends(require("plant:read"))) -> TicketDetailOut:
    with _db(principal, "plant:read") as s:
        return detail_out(_repo().get(s, ticket_id))


@router.patch("/tickets/{ticket_id}", response_model=TicketDetailOut)
def patch_ticket(ticket_id: UUID, body: TicketPatch, principal=Depends(require("plant:write")),
                 resolver: PermissionResolver = Depends(get_permission_resolver)) -> TicketDetailOut:
    changes = body.model_dump(exclude_unset=True, exclude={"your_name", "clear_due"})
    if body.clear_due:
        changes["due_on"] = None
    with _db(principal, "plant:write") as s:
        _check_labels(s, principal, resolver, body.labels or [], ticket_id=ticket_id)
        return detail_out(_repo().update_fields(s, ticket_id, _by(principal, body.your_name), **changes))


@router.post("/tickets/{ticket_id}/status", response_model=TicketDetailOut)
def set_status(ticket_id: UUID, body: StatusIn, principal=Depends(require("plant:write"))) -> TicketDetailOut:
    with _db(principal, "plant:write") as s:
        return detail_out(_repo().set_status(s, ticket_id, _by(principal, body.your_name), body.status, wait_reason=body.wait_reason,
                                             close_reason=body.close_reason, duplicate_of=body.duplicate_of))


@router.put("/tickets/{ticket_id}/assignees", response_model=TicketDetailOut)
def set_assignees(ticket_id: UUID, body: AssigneesIn, principal=Depends(require("plant:write"))) -> TicketDetailOut:
    with _db(principal, "plant:write") as s:
        _people(s, ticket_id, [a.user_id for a in body.assignees])
        return detail_out(_repo().set_assignees(s, ticket_id, _by(principal, body.your_name), [_person(a) for a in body.assignees]))


@router.put("/tickets/{ticket_id}/owner", response_model=TicketDetailOut)
def set_owner(ticket_id: UUID, body: OwnerIn, principal=Depends(require("plant:write"))) -> TicketDetailOut:
    with _db(principal, "plant:write") as s:
        _people(s, ticket_id, [body.owner.user_id])
        return detail_out(_repo().set_owner(s, ticket_id, _by(principal, body.your_name), _person(body.owner)))


@router.post("/tickets/{ticket_id}/comments", response_model=TicketDetailOut, status_code=201)
def add_comment(ticket_id: UUID, body: CommentIn, principal=Depends(require("plant:write"))) -> TicketDetailOut:
    with _db(principal, "plant:write") as s:
        return detail_out(_repo().add_comment(s, ticket_id, _by(principal, body.your_name), body.text, attachment_ids=body.attachment_ids,
                                              people=_known(s, body.people)))


@router.patch("/ticket-comments/{comment_id}", response_model=TicketDetailOut)
def edit_comment(comment_id: UUID, body: CommentEditIn, principal=Depends(require("plant:write"))) -> TicketDetailOut:
    with _db(principal, "plant:write") as s:
        return detail_out(_repo().edit_comment(s, comment_id, body.text))


@router.delete("/ticket-comments/{comment_id}", response_model=TicketDetailOut)
def remove_comment(comment_id: UUID, principal=Depends(require("plant:write"))) -> TicketDetailOut:
    with _db(principal, "plant:write") as s:
        return detail_out(_repo().remove_comment(s, comment_id))


@router.post("/tickets/{ticket_id}/links", response_model=TicketDetailOut, status_code=201)
def add_link(ticket_id: UUID, body: LinkIn, principal=Depends(require("plant:write"))) -> TicketDetailOut:
    with _db(principal, "plant:write") as s:
        return detail_out(_repo().add_link(s, ticket_id, _by(principal, body.your_name), kind=body.kind, target=body.target,
                                           ref=body.ref, label=body.label, href=body.href))


@router.delete("/tickets/{ticket_id}/links/{link_id}", response_model=TicketDetailOut)
def remove_link(ticket_id: UUID, link_id: UUID, your_name: str = Query(min_length=1, max_length=120),
                principal=Depends(require("plant:write"))) -> TicketDetailOut:
    with _db(principal, "plant:write") as s:
        return detail_out(_repo().remove_link(s, ticket_id, _by(principal, your_name), link_id))


@router.post("/tickets/{ticket_id}/attachments", response_model=TicketDetailOut, status_code=201)
def add_attachment(ticket_id: UUID, body: AttachmentIn, principal=Depends(require("plant:write"))) -> TicketDetailOut:
    with _db(principal, "plant:write") as s:
        return detail_out(_repo().add_attachment(s, ticket_id, _by(principal, body.your_name), name=body.name, mime=body.mime,
                                                 size_bytes=body.size_bytes, storage_key=body.storage_key, preview_key=body.preview_key,
                                                 sample=body.sample))


@router.put("/tickets/{ticket_id}/following", response_model=TicketDetailOut)
def set_following(ticket_id: UUID, body: FollowIn, principal=Depends(require("plant:read"))) -> TicketDetailOut:
    with _db(principal, "plant:read") as s:
        return detail_out(_repo().set_following(s, ticket_id, _by(principal, body.your_name), body.follow))


@router.get("/ticket-notices", response_model=list[NoticeOut])
def my_notices(unread: bool = False, limit: int = Query(default=PAGE, ge=1, le=200), principal=Depends(require("plant:read"))) -> list[NoticeOut]:
    with _db(principal, "plant:read") as s:
        return [NoticeOut(**{k: n[k] for k in ("id", "ticket_id", "number", "title", "text", "created_at", "read_at")}, code=f"#{n['number']}")
                for n in _repo().notices(s, unread_only=unread, limit=limit)]


@router.post("/ticket-notices/read", status_code=204)
def read_notices(body: ReadIn, principal=Depends(require("plant:read"))) -> None:
    with _db(principal, "plant:read") as s:
        _repo().mark_notices_read(s, body.ticket_id)
