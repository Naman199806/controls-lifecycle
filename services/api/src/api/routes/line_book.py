"""Line book: one shared book per plant, with a page per plant, line and machine, plus free pages (brief 202).

Pages
GET   /plants/{id}/book                        overview: pages, recently changed, announcements, "waiting for you", my notices
GET   /lines/{id}/book                         the line page (made from its template the first time)
GET   /machines/{id}/book                      the machine page
POST  /plants/{id}/book/pages                  a free page ("Night shift handbook")
GET   /book/pages/{id}                         the page with its sections (approved content)
PATCH /book/pages/{id}                         title, owner, Restricted and viewers (free pages)
POST  /book/pages/{id}/archive                 archive or restore a free page (nothing is deleted)
GET   /book/pages/{id}/key-facts               the Key facts card of a line or machine page
Sections
POST  /book/pages/{id}/sections                add an empty section of a type
PUT   /book/sections/{id}                      General: saved and published at once (Controlled: 409, propose a change)
POST  /book/sections/{id}/revert               General: put an older version back
GET   /book/sections/{id}/versions             every version with who and when
GET   /book/sections/{id}/versions/{n}/diff    version n against the one before (or ?against=)
Changes (Controlled sections, mirrored in Management of change, brief 125)
POST  /book/sections/{id}/changes              propose a change (submit=true sends it for review)
GET   /plants/{id}/book/changes                list: status, waiting_for_me, mine, line, page
GET   /book/changes/{id}                       the request, side-by-side diff, teams, comment thread
PATCH /book/changes/{id}                       edit a draft or a request sent back
POST  /book/changes/{id}/submit | withdraw | comments
POST  /book/changes/{id}/decisions             a required team: approve | reject | changes
Acknowledgements, settings, search, audit
GET   /book/acks/mine, POST /book/acks/{id}/ack, GET /lines/{id}/book/unacknowledged
GET   /plants/{id}/book/settings, PUT /plants/{id}/book/settings/{type} (admin), POST .../{type}/make-general
GET   /plants/{id}/book/search?q=              page and section text (Ctrl K)
GET   /plants/{id}/book/audit?format=csv|pdf|json&page_id=

Everyone in the plant reads every page (Restricted free pages: owner, listed viewers, admins). Changing needs plant:write.
Fixed rules only (store.line_book_rules): no LLM decides or approves anything here. Read-only toward the plant: an approved
setpoint is a record and an instruction to people; nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import csv
import io
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["line-book"])
FORMULA_GUARD = ("=", "+", "-", "@", "\t", "\r")
Decision = Literal["approve", "reject", "changes"]
Status = Literal["draft", "in_review", "approved", "published", "rejected", "changes_requested", "withdrawn", "open"]


def _repo():
    from store import line_book

    return line_book


@contextmanager
def _db(principal: Any, scope: str) -> Iterator[Any]:
    if not principal.has_scope(scope):
        raise HTTPException(403, f"Missing scope: {scope}")
    with tenant_db(principal) as s:
        yield s


def _me(principal: Any, name: Optional[str]) -> tuple[UUID, str]:
    if not principal.user_id:
        raise HTTPException(403, "A signed-in person is needed for the line book")
    n = (name or "").strip()
    if not n:
        raise HTTPException(422, "Your name is required")
    return UUID(str(principal.user_id)), n


# ---- schemas ----------------------------------------------------------------------------------------------------

class PathItem(BaseModel):
    kind: Literal["plant", "line", "machine"]
    id: UUID
    name: str


class PageSummary(BaseModel):
    id: UUID
    plant_id: UUID
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    kind: Literal["plant", "line", "machine", "free"]
    title: str
    owner_id: Optional[UUID]
    owner_name: Optional[str]
    restricted: bool
    archived: bool
    path: list[PathItem]
    created_by_name: Optional[str]
    created_at: datetime
    updated_at: datetime
    unacknowledged: int
    section_count: Optional[int] = None


class SectionOut(BaseModel):
    id: UUID
    page_id: UUID
    position: int
    type: str
    title: str
    content_kind: Literal["rich_text", "table", "checklist", "gallery", "contacts", "links"]
    content: dict[str, Any]
    version: int
    controlled: bool
    ack: bool
    team_names: list[str]
    updated_by_name: Optional[str]
    updated_at: datetime
    open_changes: int


class PageOut(PageSummary):
    viewers: list[UUID]
    sections: list[SectionOut]


class RecentOut(BaseModel):
    section_id: UUID
    page_id: UUID
    page_title: str
    section_title: str
    version: int
    summary: str
    by_name: str
    created_at: datetime


class AnnouncementOut(BaseModel):
    section_id: UUID
    page_id: UUID
    page_title: str
    text: str
    updated_at: datetime
    by_name: Optional[str]


class AckOut(BaseModel):
    id: UUID
    page_id: UUID
    section_id: UUID
    line_id: Optional[UUID]
    version: int
    change_id: Optional[UUID]
    headline: str
    required: bool
    created_at: datetime
    seen_at: Optional[datetime]
    acked_at: Optional[datetime]


class TeamStateOut(BaseModel):
    team_id: UUID
    name: str
    state: Literal["pending", "approved", "rejected", "changes"]
    by_name: Optional[str]
    comment: Optional[str]
    at: Optional[datetime]
    mine: bool


class ChangeSummary(BaseModel):
    id: UUID
    plant_id: UUID
    ref: str
    kind: Literal["edit", "make_general"]
    section_id: Optional[UUID]
    page_id: Optional[UUID]
    page_title: Optional[str]
    section_title: Optional[str]
    section_type: str
    section_label: str
    status: str
    title: str
    reason: str
    base_version: int
    current_version: Optional[int]
    effective_on: Optional[date]
    impact: dict[str, Any]
    ticket_id: Optional[UUID]
    project_id: Optional[UUID]
    moc_id: Optional[UUID]
    moc_ref: Optional[str]
    moc_status: Optional[str]
    attachments: list[dict[str, Any]]
    round: int
    requested_by: Optional[UUID]
    requested_by_name: str
    created_at: datetime
    submitted_at: Optional[datetime]
    decided_at: Optional[datetime]
    published_at: Optional[datetime]
    published_version: Optional[int]
    closed_reason: Optional[str]
    updated_at: datetime
    teams: list[TeamStateOut]
    approval: str
    pending: list[str]
    waiting_for_me: bool
    mine: bool


class EventOut(BaseModel):
    id: UUID
    kind: Literal["comment", "state"]
    body: str
    by_id: Optional[UUID]
    by_name: str
    created_at: datetime


class DiffRow(BaseModel):
    id: str
    status: Literal["same", "changed", "added", "removed"]
    cells: dict[str, dict[str, Any]]


class DiffOut(BaseModel):
    kind: str
    changed: bool
    summary: str
    lines: list[dict[str, str]]
    columns: list[dict[str, Any]]
    rows: list[DiffRow]
    from_version: Optional[int] = None
    to_version: Optional[int] = None


class ChangeDetail(ChangeSummary):
    events: list[EventOut]
    proposed_content: Optional[dict[str, Any]] = None
    proposed_title: Optional[str] = None
    content_kind: Optional[str] = None
    approved_content: Optional[dict[str, Any]] = None
    diff: Optional[DiffOut] = None
    stale: bool = False


class ChangeList(BaseModel):
    items: list[ChangeSummary]


class ReminderOut(BaseModel):
    change_id: UUID
    ref: str
    title: str
    level: Literal["remind", "escalate"]
    waiting_teams: list[str]
    remind: list[str]
    escalate_to: list[str]
    submitted_at: Optional[datetime]


class Overview(BaseModel):
    plant_id: UUID
    pages: list[PageSummary]
    recent: list[RecentOut]
    announcements: list[AnnouncementOut]
    waiting_for_you: list[ChangeSummary]
    my_acks: list[AckOut]
    reminders: list[ReminderOut]


class VersionOut(BaseModel):
    version: int
    title: str
    summary: str
    by_name: str
    created_at: datetime
    change_id: Optional[UUID]
    reverted_to: Optional[int]


class FactOut(BaseModel):
    key: str
    label: str
    value: Optional[str]


class KeyFacts(BaseModel):
    page_id: UUID
    title: str
    facts: list[FactOut]
    updated_at: datetime
    unacknowledged: int
    open_changes: int


class UnackItem(BaseModel):
    user_id: UUID
    user_name: str
    headline: str
    since: datetime


class Unacknowledged(BaseModel):
    count: int
    people: list[str]
    items: list[UnackItem]


class TypeOut(BaseModel):
    key: str
    label: str
    content_kind: str
    controlled: bool
    team_ids: list[UUID]
    team_names: list[str]
    ack: bool
    hint: str


class TeamRef(BaseModel):
    id: UUID
    name: str


class SettingsOut(BaseModel):
    plant_id: UUID
    source: str
    teams: list[TeamRef]
    types: list[TypeOut]


class SearchHit(BaseModel):
    type: Literal["page", "section"]
    page_id: UUID
    section_id: Optional[UUID]
    page_title: str
    section_title: Optional[str]
    snippet: str


class FreePageIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    your_name: str = Field(min_length=1, max_length=120)
    restricted: bool = False
    viewers: list[UUID] = Field(default_factory=list, max_length=100)
    sections: list[str] = Field(default_factory=lambda: ["notes"], max_length=10)


class PagePatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    owner_id: Optional[UUID] = None
    owner_name: Optional[str] = Field(default=None, max_length=120)
    restricted: Optional[bool] = None
    viewers: Optional[list[UUID]] = Field(default=None, max_length=100)


class ArchiveIn(BaseModel):
    archived: bool = True


class SectionAddIn(BaseModel):
    type: str = Field(min_length=1, max_length=40)
    title: Optional[str] = Field(default=None, max_length=200)
    your_name: str = Field(min_length=1, max_length=120)


class SectionSaveIn(BaseModel):
    content: dict[str, Any]
    title: Optional[str] = Field(default=None, max_length=200)
    base_version: Optional[int] = Field(default=None, ge=0)
    summary: str = Field(default="", max_length=500)
    your_name: str = Field(min_length=1, max_length=120)


class RevertIn(BaseModel):
    version: int = Field(ge=1)
    your_name: str = Field(min_length=1, max_length=120)


class ChangeIn(BaseModel):
    content: dict[str, Any]
    title: Optional[str] = Field(default=None, max_length=200)
    reason: str = Field(default="", max_length=2000)
    impact: Optional[dict[str, Any]] = None
    effective_on: Optional[date] = None
    ticket_id: Optional[UUID] = None
    project_id: Optional[UUID] = None
    attachments: Optional[list[dict[str, Any]]] = Field(default=None, max_length=20)
    submit: bool = False
    your_name: str = Field(min_length=1, max_length=120)


class ChangePatch(BaseModel):
    content: Optional[dict[str, Any]] = None
    title: Optional[str] = Field(default=None, max_length=200)
    reason: Optional[str] = Field(default=None, max_length=2000)
    impact: Optional[dict[str, Any]] = None
    effective_on: Optional[date] = None
    clear_effective: bool = False
    ticket_id: Optional[UUID] = None
    project_id: Optional[UUID] = None
    attachments: Optional[list[dict[str, Any]]] = Field(default=None, max_length=20)
    your_name: str = Field(min_length=1, max_length=120)


class NameIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(default="", max_length=2000)


class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    your_name: str = Field(min_length=1, max_length=120)


class DecisionIn(BaseModel):
    team_id: UUID
    decision: Decision
    comment: str = Field(default="", max_length=2000)
    your_name: str = Field(min_length=1, max_length=120)


class TypePatch(BaseModel):
    controlled: Optional[bool] = None
    team_ids: Optional[list[UUID]] = Field(default=None, max_length=30)
    ack: Optional[bool] = None


class MakeGeneralIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    your_name: str = Field(min_length=1, max_length=120)


def _summary(d: dict[str, Any]) -> ChangeSummary:
    return ChangeSummary(**{k: d[k] for k in ChangeSummary.model_fields})


def _detail(d: dict[str, Any]) -> ChangeDetail:
    return ChangeDetail(**{k: d.get(k) for k in ChangeDetail.model_fields if k in d})


def _page_out(d: dict[str, Any]) -> PageOut:
    return PageOut(**{k: d[k] for k in PageOut.model_fields if k in d})


# ---- pages ------------------------------------------------------------------------------------------------------

@router.get("/plants/{plant_id}/book", response_model=Overview)
def overview(plant_id: UUID, principal=Depends(require("plant:read"))) -> Overview:
    with _db(principal, "plant:read") as s:
        d = _repo().overview(s, plant_id)
    return Overview(plant_id=plant_id, pages=[PageSummary(**{k: p[k] for k in PageSummary.model_fields if k in p}) for p in d["pages"]],
                    recent=[RecentOut(**{k: r[k] for k in RecentOut.model_fields}) for r in d["recent"]],
                    announcements=[AnnouncementOut(**a) for a in d["announcements"]],
                    waiting_for_you=[_summary(c) for c in d["waiting_for_you"]],
                    my_acks=[AckOut(**{k: a[k] for k in AckOut.model_fields}) for a in d["my_acks"]],
                    reminders=[ReminderOut(**r) for r in d["reminders"]])


@router.get("/lines/{line_id}/book", response_model=PageOut)
def line_page(line_id: UUID, your_name: str = Query("Racklore", max_length=120), principal=Depends(require("plant:read"))) -> PageOut:
    with _db(principal, "plant:read") as s:
        by = _me(principal, your_name)
        return _page_out(_repo().get_page(s, _repo().ensure_page(s, by, line_id=line_id)))


@router.get("/machines/{machine_id}/book", response_model=PageOut)
def machine_page(machine_id: UUID, your_name: str = Query("Racklore", max_length=120), principal=Depends(require("plant:read"))) -> PageOut:
    with _db(principal, "plant:read") as s:
        by = _me(principal, your_name)
        return _page_out(_repo().get_page(s, _repo().ensure_page(s, by, machine_id=machine_id)))


@router.get("/plants/{plant_id}/book/page", response_model=PageOut)
def plant_page(plant_id: UUID, your_name: str = Query("Racklore", max_length=120), principal=Depends(require("plant:read"))) -> PageOut:
    with _db(principal, "plant:read") as s:
        by = _me(principal, your_name)
        return _page_out(_repo().get_page(s, _repo().ensure_page(s, by, plant_id=plant_id)))


@router.post("/plants/{plant_id}/book/pages", response_model=PageOut, status_code=201)
def create_page(plant_id: UUID, body: FreePageIn, principal=Depends(require("plant:write"))) -> PageOut:
    with _db(principal, "plant:write") as s:
        by = _me(principal, body.your_name)
        pid = _repo().create_free_page(s, plant_id, body.title, by, restricted=body.restricted, viewers=body.viewers, sections=body.sections)
        return _page_out(_repo().get_page(s, pid))


@router.get("/book/pages/{page_id}", response_model=PageOut)
def get_page(page_id: UUID, principal=Depends(require("plant:read"))) -> PageOut:
    with _db(principal, "plant:read") as s:
        return _page_out(_repo().get_page(s, page_id))


@router.patch("/book/pages/{page_id}", response_model=PageOut)
def patch_page(page_id: UUID, body: PagePatch, principal=Depends(require("plant:write"))) -> PageOut:
    with _db(principal, "plant:write") as s:
        owner = (body.owner_id, body.owner_name.strip()) if body.owner_id and body.owner_name and body.owner_name.strip() else None
        _repo().update_page(s, page_id, title=body.title, owner=owner, restricted=body.restricted, viewers=body.viewers)
        return _page_out(_repo().get_page(s, page_id))


@router.post("/book/pages/{page_id}/archive", response_model=PageOut)
def archive_page(page_id: UUID, body: ArchiveIn, principal=Depends(require("plant:write"))) -> PageOut:
    with _db(principal, "plant:write") as s:
        _repo().archive_page(s, page_id, body.archived)
        return _page_out(_repo().get_page(s, page_id))


@router.get("/book/pages/{page_id}/key-facts", response_model=KeyFacts)
def key_facts(page_id: UUID, principal=Depends(require("plant:read"))) -> KeyFacts:
    with _db(principal, "plant:read") as s:
        d = _repo().key_facts(s, page_id)
    return KeyFacts(**{**d, "facts": [FactOut(**f) for f in d["facts"]]})


# ---- sections ---------------------------------------------------------------------------------------------------

@router.post("/book/pages/{page_id}/sections", response_model=SectionOut, status_code=201)
def add_section(page_id: UUID, body: SectionAddIn, principal=Depends(require("plant:write"))) -> SectionOut:
    with _db(principal, "plant:write") as s:
        return SectionOut(**_repo().add_section(s, page_id, body.type, body.title, _me(principal, body.your_name)))


@router.put("/book/sections/{section_id}", response_model=SectionOut)
def save_section(section_id: UUID, body: SectionSaveIn, principal=Depends(require("plant:write"))) -> SectionOut:
    """A General section: saved and published at once. A Controlled one is a 409 (``BOOK_SECTION_CONTROLLED``): propose a change."""
    with _db(principal, "plant:write") as s:
        return SectionOut(**_repo().save_general(s, section_id, body.content, _me(principal, body.your_name), title=body.title,
                                                 base_version=body.base_version, summary=body.summary))


@router.post("/book/sections/{section_id}/revert", response_model=SectionOut)
def revert_section(section_id: UUID, body: RevertIn, principal=Depends(require("plant:write"))) -> SectionOut:
    with _db(principal, "plant:write") as s:
        return SectionOut(**_repo().revert(s, section_id, body.version, _me(principal, body.your_name)))


@router.get("/book/sections/{section_id}/versions", response_model=list[VersionOut])
def section_versions(section_id: UUID, principal=Depends(require("plant:read"))) -> list[VersionOut]:
    with _db(principal, "plant:read") as s:
        return [VersionOut(**v) for v in _repo().versions(s, section_id)]


@router.get("/book/sections/{section_id}/versions/{version}", response_model=SectionOut)
def section_version(section_id: UUID, version: int, principal=Depends(require("plant:read"))) -> SectionOut:
    """An old version, shaped like the section so the page can show it read-only."""
    with _db(principal, "plant:read") as s:
        cur = _repo().get_section(s, section_id)
        old = _repo().get_version(s, section_id, version)
    return SectionOut(**{**cur, "title": old["title"], "content": old["content"], "version": old["version"],
                         "updated_by_name": old["by_name"], "updated_at": old["created_at"]})


@router.get("/book/sections/{section_id}/versions/{version}/diff", response_model=DiffOut)
def section_diff(section_id: UUID, version: int, against: Optional[int] = Query(None, ge=1), principal=Depends(require("plant:read"))) -> DiffOut:
    with _db(principal, "plant:read") as s:
        return DiffOut(**_repo().diff_versions(s, section_id, version, against))


# ---- change requests --------------------------------------------------------------------------------------------

@router.post("/book/sections/{section_id}/changes", response_model=ChangeDetail, status_code=201)
def propose_change(section_id: UUID, body: ChangeIn, principal=Depends(require("plant:write"))) -> ChangeDetail:
    with _db(principal, "plant:write") as s:
        return _detail(_repo().create_change(s, section_id, _me(principal, body.your_name), content=body.content, title=body.title,
                                             reason=body.reason, impact=body.impact, effective_on=body.effective_on,
                                             ticket_id=body.ticket_id, project_id=body.project_id, attachments=body.attachments,
                                             submit=body.submit))


@router.get("/plants/{plant_id}/book/changes", response_model=ChangeList)
def list_changes(plant_id: UUID, status: Optional[Status] = None, section_id: Optional[UUID] = None, page_id: Optional[UUID] = None,
                 line_id: Optional[UUID] = None, waiting_for_me: bool = False, mine: bool = False,
                 principal=Depends(require("plant:read"))) -> ChangeList:
    with _db(principal, "plant:read") as s:
        got = _repo().list_changes(s, plant_id, status=status, section_id=section_id, page_id=page_id, line_id=line_id,
                                   waiting_for_me=waiting_for_me, mine=mine)
    return ChangeList(items=[_summary(c) for c in got])


@router.get("/book/changes/{change_id}", response_model=ChangeDetail)
def get_change(change_id: UUID, principal=Depends(require("plant:read"))) -> ChangeDetail:
    with _db(principal, "plant:read") as s:
        return _detail(_repo().get_change(s, change_id))


@router.patch("/book/changes/{change_id}", response_model=ChangeDetail)
def patch_change(change_id: UUID, body: ChangePatch, principal=Depends(require("plant:write"))) -> ChangeDetail:
    with _db(principal, "plant:write") as s:
        return _detail(_repo().update_change(s, change_id, _me(principal, body.your_name), content=body.content, title=body.title,
                                             reason=body.reason, impact=body.impact, effective_on=body.effective_on,
                                             clear_effective=body.clear_effective, ticket_id=body.ticket_id,
                                             project_id=body.project_id, attachments=body.attachments))


@router.post("/book/changes/{change_id}/submit", response_model=ChangeDetail)
def submit_change(change_id: UUID, body: NameIn, principal=Depends(require("plant:write"))) -> ChangeDetail:
    with _db(principal, "plant:write") as s:
        return _detail(_repo().submit_change(s, change_id, _me(principal, body.your_name)))


@router.post("/book/changes/{change_id}/withdraw", response_model=ChangeDetail)
def withdraw_change(change_id: UUID, body: NameIn, principal=Depends(require("plant:write"))) -> ChangeDetail:
    with _db(principal, "plant:write") as s:
        return _detail(_repo().withdraw(s, change_id, _me(principal, body.your_name), body.reason))


@router.post("/book/changes/{change_id}/comments", response_model=ChangeDetail, status_code=201)
def comment_change(change_id: UUID, body: CommentIn, principal=Depends(require("plant:write"))) -> ChangeDetail:
    with _db(principal, "plant:write") as s:
        return _detail(_repo().comment(s, change_id, _me(principal, body.your_name), body.text))


@router.post("/book/changes/{change_id}/decisions", response_model=ChangeDetail)
def decide_change(change_id: UUID, body: DecisionIn, principal=Depends(require("plant:write"))) -> ChangeDetail:
    """A required team answers. Every required team must approve; any can reject (with a reason) or ask for changes."""
    with _db(principal, "plant:write") as s:
        return _detail(_repo().decide(s, change_id, body.team_id, body.decision, _me(principal, body.your_name), comment=body.comment))


# ---- acknowledgements -------------------------------------------------------------------------------------------

@router.get("/book/acks/mine", response_model=list[AckOut])
def my_acks(all: bool = False, principal=Depends(require("plant:read"))) -> list[AckOut]:
    with _db(principal, "plant:read") as s:
        return [AckOut(**{k: a[k] for k in AckOut.model_fields}) for a in _repo().my_acks(s, pending_only=not all)]


@router.post("/book/acks/{ack_id}/ack", response_model=AckOut)
def acknowledge(ack_id: UUID, principal=Depends(require("plant:write"))) -> AckOut:
    """"Read and understood" for a change to a setting, safety rule or SOP, recorded with who and when."""
    with _db(principal, "plant:write") as s:
        a = _repo().acknowledge(s, ack_id)
    return AckOut(**{k: a[k] for k in AckOut.model_fields})


@router.get("/lines/{line_id}/book/unacknowledged", response_model=Unacknowledged)
def line_unacknowledged(line_id: UUID, principal=Depends(require("plant:read"))) -> Unacknowledged:
    with _db(principal, "plant:read") as s:
        d = _repo().unacknowledged(s, line_id=line_id)
    return Unacknowledged(**{**d, "items": [UnackItem(**i) for i in d["items"]]})


# ---- settings (the approval matrix) -----------------------------------------------------------------------------

@router.get("/plants/{plant_id}/book/settings", response_model=SettingsOut)
def get_settings(plant_id: UUID, principal=Depends(require("plant:read"))) -> SettingsOut:
    with _db(principal, "plant:read") as s:
        return SettingsOut(**_repo().settings(s, plant_id))


@router.put("/plants/{plant_id}/book/settings/{type_key}", response_model=SettingsOut)
def put_type(plant_id: UUID, type_key: str, body: TypePatch, principal=Depends(require("plant:write"))) -> SettingsOut:
    """Admins: make a type Controlled, pick its approving teams, say whether people must acknowledge a change.
    Making a Controlled type General is a 409 (``BOOK_NEEDS_APPROVAL``): use make-general."""
    with _db(principal, "plant:write") as s:
        return SettingsOut(**_repo().set_type(s, plant_id, type_key, controlled=body.controlled, team_ids=body.team_ids, ack=body.ack))


@router.post("/plants/{plant_id}/book/settings/{type_key}/make-general", response_model=ChangeDetail, status_code=201)
def make_general(plant_id: UUID, type_key: str, body: MakeGeneralIn, principal=Depends(require("plant:write"))) -> ChangeDetail:
    with _db(principal, "plant:write") as s:
        return _detail(_repo().request_make_general(s, plant_id, type_key, _me(principal, body.your_name), body.reason))


# ---- search and audit -------------------------------------------------------------------------------------------

@router.get("/plants/{plant_id}/book/search", response_model=list[SearchHit])
def search(plant_id: UUID, q: str = Query("", max_length=100), principal=Depends(require("plant:read"))) -> list[SearchHit]:
    with _db(principal, "plant:read") as s:
        return [SearchHit(**h) for h in _repo().search(s, plant_id, q)]


def _cell(v: Any) -> str:
    t = "" if v is None else (v.isoformat() if isinstance(v, (date, datetime)) else str(v))
    return "'" + t if t.startswith(FORMULA_GUARD) else t


AUDIT_HEAD = ["When (UTC)", "Page", "Section", "Event", "Version", "Who", "Detail", "Change request"]


def _audit_cells(r: dict[str, Any]) -> list[str]:
    return [_cell(x) for x in (r["at"], r["page"], r["section"], r["event"], r["version"], r["who"], r["detail"], r["change_ref"])]


def audit_csv(rows_: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(AUDIT_HEAD)
    for r in rows_:
        w.writerow(_audit_cells(r))
    return ("﻿" + buf.getvalue()).encode("utf-8")


def audit_pdf(rows_: list[dict[str, Any]], *, title: str, today: date) -> bytes:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    from ..reports.pdf import CELL, H1, HEAD, MARGIN, MUTED, _c, _NumberedCanvas, _p
    from ..reports.tokens import LINE, SUNKEN

    buf = io.BytesIO()
    page = landscape(A4)
    w = page[0] - 2 * MARGIN
    pdf = SimpleDocTemplate(buf, pagesize=page, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN, bottomMargin=14 * mm,
                            title=f"Line book history - {title}")
    esc = lambda t: str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    fracs = [0.12, 0.13, 0.13, 0.13, 0.05, 0.1, 0.27, 0.07]
    body = [[_p(esc(c).lstrip("'")) for c in _audit_cells(r)] for r in rows_]
    t = LongTable([[_p(h, HEAD) for h in AUDIT_HEAD]] + body, colWidths=[w * f for f in fracs], repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), _c(SUNKEN)), ("LINEBELOW", (0, 0), (-1, -1), 0.4, _c(LINE)),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
    story: list[Any] = [Paragraph("Line book history", MUTED), Paragraph(esc(title), H1),
                        _p(f"{len(rows_)} entries. Exported {today.isoformat()}. Nothing is ever deleted from the line book."), Spacer(1, 6), t,
                        Spacer(1, 6), Paragraph(esc("Approval rules: change control per ISO 9001:2015 8.5.6 and IATF 16949 8.5.6.1."), CELL)]

    class _Canvas(_NumberedCanvas):
        footer_left = f"Line book history · {title[:60]}"

    pdf.build(story, canvasmaker=_Canvas)
    return buf.getvalue()


@router.get("/plants/{plant_id}/book/audit")
def audit(plant_id: UUID, format: Literal["csv", "pdf", "json"] = "csv", page_id: Optional[UUID] = None,
          principal=Depends(require("plant:read"))) -> Response:
    """Full history: who changed what, who approved it, when it was published. Oldest first."""
    today = datetime.now(timezone.utc).date()
    with _db(principal, "plant:read") as s:
        got = _repo().audit_rows(s, plant_id, page_id=page_id)
        title = _repo().get_page(s, page_id)["title"] if page_id else "All pages"
    stem = f"line-book-history-{today.isoformat()}"
    if format == "json":
        from fastapi.responses import JSONResponse
        return JSONResponse({"plant_id": str(plant_id), "title": title, "count": len(got), "head": AUDIT_HEAD,
                             "rows": [_audit_cells(r) for r in got]})
    body, media = (audit_csv(got), "text/csv; charset=utf-8") if format == "csv" else (audit_pdf(got, title=title, today=today), "application/pdf")
    return Response(content=body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{stem}.{format}"',
                                                             "Cache-Control": "no-store"})
