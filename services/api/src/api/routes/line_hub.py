"""Line Hub (brief 121): every line has one official place (line main) and personal workspaces that publish into it.

Line main (read by every member, any hour)
GET   /lines/{id}/hub                         stewards, who is covering, who to ask, warnings, open requests, this week
GET   /lines/{id}/main                        released guides, SOPs, drawings, FMEAs, settings ... (kind, q, machine)
GET   /line-main/{item_id}                    one item with its released revisions (who approved, why)
POST  /line-main/{item_id}/suggest            suggest an edit from the floor: a change request, reviewed like any other
POST  /line-main/{item_id}/branch             copy the released text into my workspace to edit and publish back
GET   /lines/{id}/activity?days=7             what changed on the line and who approved it
GET   /lines/{id}/answer-sources?q=           what the troubleshoot AI / Teams bot may answer from: line main first,
                                              then only the asker's own drafts, labelled "draft"
GET   /line-hub/search?q=&line_id=            line main for everyone, plus your own workspace

Stewards and away mode
GET   /lines/{id}/stewards                    owner, backups, reviewers, with today's routing
PUT   /lines/{id}/stewards                    replace the list (saved without a backup, with a warning until one is set)
PUT   /lines/{id}/stewards/{user_id}/away     away dates (yourself, or anyone when you own the line or are an admin)

My workspace
GET   /workspace/items                        mine and shared with me (mine_only, line_id, project_id, status, q)
POST  /workspace/items                        a draft (private, or shared with named people)
GET   /workspace/items/{id}
PATCH /workspace/items/{id}
PUT   /workspace/items/{id}/sharing
GET   /workspace/projects  POST /workspace/projects
GET   /workspace/reviews                      change requests waiting for me (routed to me today)
POST  /workspace/notes/import                 one-time move of personal notes into my workspace
POST  /lines/{id}/hub/adopt-suggestions       one-time move of the line's machine-knowledge suggestions into my workspace

Publish to line (pull request)
GET   /lines/{id}/change-requests             by status
POST  /lines/{id}/change-requests             pick my drafts -> request with a readable diff and a reason
GET   /change-requests/{id}                   with today's routing and whether I may approve
POST  /change-requests/{id}/reviews           approve (merges into line main) | request_changes | comment
POST  /change-requests/{id}/resubmit          the author, after changes were requested
POST  /change-requests/{id}/close

Leaving the company (owners and admins)
GET   /line-hub/members/{user_id}/owned       everything they own on the company's lines
POST  /line-hub/members/{user_id}/handover    move it to a chosen member; nothing deleted, a record kept
POST  /line-hub/members/{user_id}/handover/skip  explicitly skip, with a reason (then removal is allowed)
GET   /line-hub/handovers

Who may approve is a fixed rule (``rules.review_routing``): the owner, or the backup covering while the owner is
away; content that touches safety (LOTO, guarding ...) always needs the owner or a safety reviewer. Nothing in line
main changes without a named approver. No LLM decides anything here. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules import review_routing as rr

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["line-hub"])
log = logging.getLogger("api.line_hub")

Kind = Literal["troubleshooting", "sop", "drawing", "fmea", "settings", "contacts", "pm_note", "machine_knowledge",
               "loto", "note"]
Role = Literal["owner", "backup", "reviewer"]
Visibility = Literal["private", "shared"]
CrStatus = Literal["open", "approved", "changes_requested", "merged", "closed"]
Decision = Literal["approve", "request_changes", "comment"]
DRAFT_LABEL = "draft"
MAIN_LABEL = "line main"
TRUST = "Line main: every change has a named approver and a reason"


def get_hub_today() -> date:
    return datetime.now(timezone.utc).date()


# ---- schemas -----------------------------------------------------------------------------------------

class StewardIn(BaseModel):
    user_id: UUID
    role: Role
    display_name: str = Field(min_length=1, max_length=120)
    safety_reviewer: bool = False
    away_from: Optional[date] = None
    away_until: Optional[date] = None


class StewardsIn(BaseModel):
    stewards: list[StewardIn] = Field(max_length=30)


class StewardOut(StewardIn):
    away_today: bool


class RoutingOut(BaseModel):
    state: Literal["routed", "unrouted"]
    primary: Optional[str]
    primary_name: Optional[str]
    covering: Optional[str]
    covering_name: Optional[str]
    approvers: list[str]
    safety: bool
    rule: str
    reasons: list[str]
    warnings: list[str]
    source: str


class StewardsOut(BaseModel):
    line_id: UUID
    stewards: list[StewardOut]
    warnings: list[str]
    covering: Optional[StewardOut] = Field(description="The backup covering today while the owner is away")
    ask: Optional[StewardOut] = Field(description="Who questions about the line go to today")
    source: str = rr.ROUTING_SOURCE


class AwayIn(BaseModel):
    away_from: Optional[date] = None
    away_until: Optional[date] = None


class MainRevisionOut(BaseModel):
    revision_id: UUID
    label: str
    approver_name: Optional[str]
    change_note: Optional[str]
    released_at: Optional[datetime]
    status: str


class MainItemOut(BaseModel):
    id: UUID
    line_id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    kind: str
    title: str
    tags: list[str]
    body: Optional[str]
    file_ref: Optional[str]
    filename: Optional[str]
    revision_id: UUID
    label: str
    approver_name: Optional[str]
    change_note: Optional[str]
    released_at: Optional[datetime]
    history: list[MainRevisionOut] = Field(default_factory=list)
    trust: str = TRUST


class MainPage(BaseModel):
    items: list[MainItemOut]
    next_cursor: Optional[str] = None


class ActivityOut(BaseModel):
    change_request_id: UUID
    title: str
    reason: str
    author_name: str
    approver_name: Optional[str]
    covering_for: Optional[str]
    source: str
    items: int
    item_titles: list[str]
    merged_at: datetime


class HubOut(BaseModel):
    line_id: UUID
    stewards: StewardsOut
    main_count: int
    main_more: bool = False
    open_change_requests: int
    waiting_on_me: int
    activity: list[ActivityOut]
    covering_note: Optional[str] = Field(description="Plain words for the line page, e.g. who covers while away")


class WorkItemIn(BaseModel):
    kind: Kind
    title: str = Field(min_length=1, max_length=300)
    body: Optional[str] = Field(default=None, max_length=50000)
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    project_id: Optional[UUID] = None
    file_ref: Optional[str] = Field(default=None, max_length=200)
    filename: Optional[str] = Field(default=None, max_length=255)
    media_type: Optional[str] = Field(default=None, max_length=120)
    tags: list[str] = Field(default_factory=list, max_length=20)
    visibility: Visibility = "private"
    shared_with: list[UUID] = Field(default_factory=list, max_length=50)


class WorkItemPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    body: Optional[str] = Field(default=None, max_length=50000)
    kind: Optional[Kind] = None
    tags: Optional[list[str]] = Field(default=None, max_length=20)
    project_id: Optional[UUID] = None
    clear_project: bool = False


class SharingIn(BaseModel):
    visibility: Visibility
    shared_with: list[UUID] = Field(default_factory=list, max_length=50)


class WorkItemOut(BaseModel):
    id: UUID
    owner_id: UUID
    mine: bool
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    project_id: Optional[UUID]
    kind: str
    title: str
    body: Optional[str]
    file_ref: Optional[str]
    filename: Optional[str]
    tags: list[str]
    visibility: str
    shared_with: list[UUID]
    status: str
    library_item_id: Optional[UUID]
    source: str
    open_change_request_id: Optional[UUID]
    created_at: datetime
    updated_at: datetime
    label: str = DRAFT_LABEL


class WorkItemPage(BaseModel):
    items: list[WorkItemOut]
    next_cursor: Optional[str] = None


class ProjectIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    line_id: Optional[UUID] = None
    horizon: Literal["short", "long"] = "short"
    visibility: Visibility = "private"
    shared_with: list[UUID] = Field(default_factory=list, max_length=50)


class ProjectOut(BaseModel):
    id: UUID
    owner_id: UUID
    line_id: Optional[UUID]
    title: str
    horizon: str
    visibility: str
    shared_with: list[UUID]
    item_count: int
    created_at: datetime


class ChangeRequestIn(BaseModel):
    item_ids: list[UUID] = Field(min_length=1, max_length=50)
    title: str = Field(min_length=1, max_length=300)
    reason: str = Field(min_length=1, max_length=2000)
    your_name: str = Field(min_length=1, max_length=120)


class LineHubSuggestIn(BaseModel):
    body: str = Field(min_length=1, max_length=50000)
    reason: str = Field(min_length=1, max_length=2000)
    your_name: str = Field(min_length=1, max_length=120)
    title: Optional[str] = Field(default=None, max_length=300)


class LineHubReviewIn(BaseModel):
    decision: Decision
    comment: Optional[str] = Field(default=None, max_length=2000)
    your_name: Optional[str] = Field(default=None, max_length=120, description="Defaults to your steward name")


class ResubmitIn(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=2000)


class CloseIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class DiffLine(BaseModel):
    op: Literal["+", "-", " "]
    text: str


class CrItemOut(BaseModel):
    id: UUID
    workspace_item_id: Optional[UUID]
    library_item_id: Optional[UUID]
    machine_id: Optional[UUID]
    kind: str
    title: str
    body: Optional[str]
    filename: Optional[str]
    before_body: Optional[str]
    diff: list[DiffLine]
    revision_id: Optional[UUID]
    is_new: bool


class ReviewOut(BaseModel):
    id: UUID
    reviewer_id: Optional[UUID]
    reviewer_name: str
    decision: str
    comment: Optional[str]
    covering_for: Optional[str]
    created_at: datetime


class ChangeRequestOut(BaseModel):
    id: UUID
    line_id: UUID
    author_id: Optional[UUID]
    author_name: str
    title: str
    reason: str
    target: str
    source: str
    status: str
    safety: bool
    safety_matched: list[str]
    diff_summary: dict[str, int]
    approver_name: Optional[str]
    covering_for: Optional[str]
    merged_at: Optional[datetime]
    closed_reason: Optional[str]
    created_at: datetime
    updated_at: datetime
    items: list[CrItemOut]
    reviews: list[ReviewOut]
    routing: Optional[RoutingOut] = Field(default=None, description="Today's routing (open requests)")
    can_approve: bool = False
    mine: bool = False


class ChangeRequestPage(BaseModel):
    items: list[ChangeRequestOut]
    next_cursor: Optional[str] = None


class SearchOut(BaseModel):
    q: str
    main: list[MainItemOut]
    workspace: list[WorkItemOut]


class AnswerSourceOut(BaseModel):
    label: Literal["line main", "draft"]
    title: str
    text: Optional[str]
    kind: str
    library_item_id: Optional[UUID]
    revision_label: Optional[str]
    workspace_item_id: Optional[UUID]


class AnswerSourcesOut(BaseModel):
    line_id: UUID
    sources: list[AnswerSourceOut]
    note: str = "Answers use line main first. A draft is used only for the person who owns it and is labelled draft."


class PersonalNoteIn(BaseModel):
    key: str = Field(min_length=1, max_length=150)
    title: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=50000)
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None


class NotesImportIn(BaseModel):
    notes: list[PersonalNoteIn] = Field(max_length=500)


class MoveOut(BaseModel):
    created: int
    skipped: int
    item_ids: list[UUID]


class OwnedOut(BaseModel):
    kind: Literal["workspace_item", "workspace_project", "change_request", "stewardship"]
    id: UUID
    title: str
    line_id: Optional[UUID]
    detail: Optional[str]


class OwnedList(BaseModel):
    user_id: UUID
    items: list[OwnedOut]
    handover_required: bool


class HandoverIn(BaseModel):
    to_user: UUID
    to_name: str = Field(min_length=1, max_length=120)
    line_id: Optional[UUID] = None


class SkipIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


class HandoverOut(BaseModel):
    id: UUID
    from_user: UUID
    to_user: Optional[UUID]
    to_name: Optional[str]
    line_id: Optional[UUID]
    skipped: bool
    reason: Optional[str]
    items_moved: dict[str, Any]
    at: datetime


# ---- mapping helpers ------------------------------------------------------------------------------------

def _rr_stewards(stewards: list[Any]) -> list[rr.Steward]:
    return [rr.Steward(user_id=str(x.user_id), role=x.role, display_name=x.display_name, away_from=x.away_from,
                       away_until=x.away_until, safety_reviewer=x.safety_reviewer) for x in stewards]


def _st_out(x: Any, today: date) -> StewardOut:
    return StewardOut(user_id=x.user_id, role=x.role, display_name=x.display_name, safety_reviewer=x.safety_reviewer,
                      away_from=x.away_from, away_until=x.away_until,
                      away_today=rr.is_away(_rr_stewards([x])[0], today))


def stewards_out(line_id: UUID, stewards: list[Any], today: date) -> StewardsOut:
    rs = _rr_stewards(stewards)
    by_id = {str(x.user_id): x for x in stewards}
    cov = rr.covering(rs, today)
    ask = rr.route_question(rs, today)
    return StewardsOut(line_id=line_id, stewards=[_st_out(x, today) for x in stewards],
                       warnings=rr.check_stewards(rs),
                       covering=_st_out(by_id[cov.user_id], today) if cov else None,
                       ask=_st_out(by_id[ask.user_id], today) if ask else None)


def routing_out(r: rr.Routing, stewards: list[Any]) -> RoutingOut:
    names = {str(x.user_id): x.display_name for x in stewards}
    return RoutingOut(state=r.state, primary=r.primary, primary_name=names.get(r.primary or ""),
                      covering=r.covering, covering_name=names.get(r.covering or ""), approvers=r.approvers,
                      safety=r.safety, rule=r.rule, reasons=r.reasons, warnings=r.warnings, source=r.source)


def _main_out(m: Any) -> MainItemOut:
    return MainItemOut(id=m.id, line_id=m.line_id, machine_id=m.machine_id, machine_name=m.machine_name, kind=m.kind,
                       title=m.title, tags=m.tags, body=m.body, file_ref=m.file_ref, filename=m.filename,
                       revision_id=m.revision_id, label=m.label, approver_name=m.approver_name,
                       change_note=m.change_note, released_at=m.released_at,
                       history=[MainRevisionOut(**h.__dict__) for h in m.history])


def _wi_out(w: Any, me: str) -> WorkItemOut:
    return WorkItemOut(id=w.id, owner_id=w.owner_id, mine=str(w.owner_id) == me, line_id=w.line_id,
                       machine_id=w.machine_id, project_id=w.project_id, kind=w.kind, title=w.title, body=w.body,
                       file_ref=w.file_ref, filename=w.filename, tags=w.tags, visibility=w.visibility,
                       shared_with=w.shared_with, status=w.status, library_item_id=w.library_item_id, source=w.source,
                       open_change_request_id=w.open_change_request_id, created_at=w.created_at,
                       updated_at=w.updated_at)


def _pj_out(p: Any) -> ProjectOut:
    return ProjectOut(id=p.id, owner_id=p.owner_id, line_id=p.line_id, title=p.title, horizon=p.horizon,
                      visibility=p.visibility, shared_with=p.shared_with, item_count=p.item_count,
                      created_at=p.created_at)


def _activity_out(a: Any) -> ActivityOut:
    return ActivityOut(change_request_id=a.change_request_id, title=a.title, reason=a.reason,
                       author_name=a.author_name, approver_name=a.approver_name, covering_for=a.covering_for,
                       source=a.source, items=a.items, item_titles=a.item_titles, merged_at=a.merged_at)


def _route(cr: Any, stewards: list[Any], today: date) -> rr.Routing:
    return rr.route_review(_rr_stewards(stewards), author_id=str(cr.author_id or ""), safety=cr.safety, today=today)


def cr_out(cr: Any, stewards: list[Any], today: date, me: str) -> ChangeRequestOut:
    open_ = cr.status in ("open", "changes_requested", "approved")
    r = _route(cr, stewards, today) if open_ else None
    return ChangeRequestOut(
        id=cr.id, line_id=cr.line_id, author_id=cr.author_id, author_name=cr.author_name, title=cr.title,
        reason=cr.reason, target=cr.target, source=cr.source, status=cr.status, safety=cr.safety,
        safety_matched=cr.safety_matched, diff_summary=cr.diff_summary, approver_name=cr.approver_name,
        covering_for=cr.covering_for, merged_at=cr.merged_at, closed_reason=cr.closed_reason,
        created_at=cr.created_at, updated_at=cr.updated_at,
        items=[CrItemOut(id=i.id, workspace_item_id=i.workspace_item_id, library_item_id=i.library_item_id,
                         machine_id=i.machine_id, kind=i.kind, title=i.title, body=i.body, filename=i.filename,
                         before_body=i.before_body, diff=[DiffLine(**d) for d in i.diff], revision_id=i.revision_id,
                         is_new=i.before_revision_id is None and i.revision_id is None and i.library_item_id is None)
               for i in cr.items],
        reviews=[ReviewOut(**v.__dict__) for v in cr.reviews],
        routing=routing_out(r, stewards) if r else None,
        can_approve=bool(r and cr.status == "open" and rr.can_approve(r, me)),
        mine=str(cr.author_id) == me)


def _safety(items: list[tuple[str, str, Optional[str], list[str]]]) -> tuple[bool, list[str]]:
    matched: list[str] = []
    for kind, title, body, tags in items:
        hit = rr.safety_content(kind, title, body or "", tags=tags)
        matched += [m for m in hit.matched if m not in matched]
    return bool(matched), matched[:20]


def _me(principal: Any) -> str:
    if not principal.user_id:
        raise HTTPException(403, "A signed-in person is needed for the line hub")
    return str(principal.user_id)


# ---- line main ---------------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/hub", response_model=HubOut)
def line_hub_page(line_id: UUID, principal=Depends(require("plant:read")),
                  today: date = Depends(get_hub_today)) -> HubOut:
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        stewards = hub.list_stewards(s, line_id)
        main = hub.line_main(s, line_id, limit=200)
        crs = hub.list_change_requests(s, line_id=line_id, status=["open", "changes_requested", "approved"],
                                       limit=200).items
        acts = hub.activity(s, line_id, days=7)
    so = stewards_out(line_id, stewards, today)
    waiting = sum(1 for c in crs if c.status == "open" and rr.can_approve(_route(c, stewards, today), me))
    note = None
    owner = next((x for x in so.stewards if x.role == "owner"), None)
    if owner and owner.away_today:
        note = (f"{owner.display_name} is away until {owner.away_until.isoformat() if owner.away_until else 'further notice'}. "
                + (f"{so.covering.display_name} is covering reviews and questions." if so.covering else
                   "No backup is available: add one."))
    return HubOut(line_id=line_id, stewards=so, main_count=len(main.items), main_more=main.next_cursor is not None,
                  open_change_requests=len(crs), waiting_on_me=waiting, activity=[_activity_out(a) for a in acts],
                  covering_note=note)


@router.get("/lines/{line_id}/main", response_model=MainPage)
def list_main(line_id: UUID, kind: Optional[Kind] = None, q: Optional[str] = Query(None, max_length=100),
              machine_id: Optional[UUID] = None, cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
              principal=Depends(require("plant:read"))) -> MainPage:
    from store import line_hub as hub
    with tenant_db(principal) as s:
        page = hub.line_main(s, line_id, kind=kind, q=q, machine_id=machine_id, cursor=cursor, limit=limit)
    return MainPage(items=[_main_out(m) for m in page.items], next_cursor=page.next_cursor)


@router.get("/line-main/{item_id}", response_model=MainItemOut)
def get_main(item_id: UUID, principal=Depends(require("plant:read"))) -> MainItemOut:
    from store import line_hub as hub
    with tenant_db(principal) as s:
        return _main_out(hub.main_item(s, item_id))


@router.post("/line-main/{item_id}/suggest", response_model=ChangeRequestOut, status_code=201)
def suggest(item_id: UUID, body: LineHubSuggestIn, principal=Depends(require("plant:read")),
            today: date = Depends(get_hub_today)) -> ChangeRequestOut:
    """Anyone on the line (maintenance included) suggests an edit; it waits for a steward like any change."""
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        m = hub.main_item(s, item_id)
        stewards = hub.list_stewards(s, m.line_id)
        safety, matched = _safety([(m.kind, body.title or m.title, body.body, m.tags)])
        r = rr.route_review(_rr_stewards(stewards), author_id=me, safety=safety, today=today)
        cr = hub.suggest_edit(s, item_id, body=body.body, reason=body.reason, author_name=body.your_name,
                              title=body.title, safety=safety, safety_matched=matched,
                              routing=r.model_dump(), reviewers=[UUID(a) for a in r.approvers])
    log.info("line_hub.suggest", extra={"event": "line_hub.suggest", "change_request_id": str(cr.id)})
    return cr_out(cr, stewards, today, me)


@router.post("/line-main/{item_id}/branch", response_model=WorkItemOut, status_code=201)
def branch(item_id: UUID, principal=Depends(require("plant:read"))) -> WorkItemOut:
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        return _wi_out(hub.branch_from_main(s, item_id), me)


@router.get("/lines/{line_id}/activity", response_model=list[ActivityOut])
def line_activity(line_id: UUID, days: int = Query(7, ge=1, le=366),
                  principal=Depends(require("plant:read"))) -> list[ActivityOut]:
    from store import line_hub as hub
    with tenant_db(principal) as s:
        return [_activity_out(a) for a in hub.activity(s, line_id, days=days)]


@router.get("/lines/{line_id}/answer-sources", response_model=AnswerSourcesOut)
def answer_sources(line_id: UUID, q: Optional[str] = Query(None, max_length=100),
                   limit: int = Query(20, ge=1, le=50), principal=Depends(require("plant:read"))) -> AnswerSourcesOut:
    from store import line_hub as hub
    _me(principal)
    with tenant_db(principal) as s:
        got = hub.answer_sources(s, line_id, q=q, limit=limit)
    return AnswerSourcesOut(line_id=line_id, sources=[AnswerSourceOut(**g.__dict__) for g in got])


@router.get("/line-hub/search", response_model=SearchOut)
def search(q: str = Query(min_length=1, max_length=100), line_id: Optional[UUID] = None,
           principal=Depends(require("plant:read"))) -> SearchOut:
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        got = hub.search(s, q, line_id=line_id)
    return SearchOut(q=q, main=[_main_out(m) for m in got.main], workspace=[_wi_out(w, me) for w in got.workspace])


# ---- stewards ----------------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/stewards", response_model=StewardsOut)
def get_stewards(line_id: UUID, principal=Depends(require("plant:read")),
                 today: date = Depends(get_hub_today)) -> StewardsOut:
    from store import line_hub as hub
    from store._sql import require_visible
    with tenant_db(principal) as s:
        require_visible(s, "line", line_id)
        return stewards_out(line_id, hub.list_stewards(s, line_id), today)


def _is_admin(s: Any) -> bool:
    from store._sql import one_or_none
    r = one_or_none(s, "select :t in (select my_admin_tenant_ids()) as ok", t=s.tenant_id)
    return bool(r and r.ok)


def _may_manage(s: Any, stewards: list[Any], me: str) -> bool:
    owner = next((x for x in stewards if x.role == "owner"), None)
    return owner is None or str(owner.user_id) == me or _is_admin(s)


@router.put("/lines/{line_id}/stewards", response_model=StewardsOut)
def put_stewards(line_id: UUID, body: StewardsIn, principal=Depends(require("plant:write")),
                 today: date = Depends(get_hub_today)) -> StewardsOut:
    """The line owner (or an admin; anyone while the line has no owner) sets the stewards."""
    from store import line_hub as hub
    me = _me(principal)
    try:
        rr.check_stewards([rr.Steward(user_id=str(x.user_id), role=x.role, display_name=x.display_name,
                                      away_from=x.away_from, away_until=x.away_until) for x in body.stewards])
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    with tenant_db(principal) as s:
        if not _may_manage(s, hub.list_stewards(s, line_id), me):
            raise HTTPException(403, "Only the line owner or an admin changes the stewards")
        got = hub.set_stewards(s, line_id, [hub.StewardIn(**x.model_dump()) for x in body.stewards])
    return stewards_out(line_id, got, today)


@router.put("/lines/{line_id}/stewards/{user_id}/away", response_model=StewardsOut)
def put_away(line_id: UUID, user_id: UUID, body: AwayIn, principal=Depends(require("plant:read")),
             today: date = Depends(get_hub_today)) -> StewardsOut:
    """Set your own away dates (or anyone's when you own the line or are an admin). Reviews and questions route to
    the backup automatically while the owner is away."""
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        if str(user_id) != me and not _may_manage(s, hub.list_stewards(s, line_id), me):
            raise HTTPException(403, "Set your own away dates; the line owner or an admin sets others'")
        hub.set_away(s, line_id, user_id, body.away_from, body.away_until)
        stewards = hub.list_stewards(s, line_id)
        rs = _rr_stewards(stewards)
        for c in hub.list_change_requests(s, line_id=line_id, status=["open", "changes_requested"], limit=200).items:
            r = rr.route_review(rs, author_id=str(c.author_id or ""), safety=c.safety, today=today)
            hub.set_routing(s, c.id, r.model_dump(), [UUID(a) for a in r.approvers])
    return stewards_out(line_id, stewards, today)


# ---- workspace ----------------------------------------------------------------------------------------------

@router.get("/workspace/items", response_model=WorkItemPage)
def list_items(mine_only: bool = False, line_id: Optional[UUID] = None, project_id: Optional[UUID] = None,
               status: Optional[Literal["draft", "in_review", "published"]] = None,
               q: Optional[str] = Query(None, max_length=100), cursor: Optional[str] = None,
               limit: int = Query(50, ge=1, le=200), principal=Depends(require("plant:read"))) -> WorkItemPage:
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        page = hub.list_items(s, mine_only=mine_only, line_id=line_id, project_id=project_id, status=status, q=q,
                              cursor=cursor, limit=limit)
    return WorkItemPage(items=[_wi_out(w, me) for w in page.items], next_cursor=page.next_cursor)


@router.post("/workspace/items", response_model=WorkItemOut, status_code=201)
def create_item(body: WorkItemIn, principal=Depends(require("plant:read"))) -> WorkItemOut:
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        return _wi_out(hub.create_item(s, hub.WorkItemIn(**body.model_dump())), me)


@router.get("/workspace/items/{item_id}", response_model=WorkItemOut)
def get_item(item_id: UUID, principal=Depends(require("plant:read"))) -> WorkItemOut:
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        return _wi_out(hub.get_item(s, item_id), me)


@router.patch("/workspace/items/{item_id}", response_model=WorkItemOut)
def patch_item(item_id: UUID, body: WorkItemPatch, principal=Depends(require("plant:read"))) -> WorkItemOut:
    from store import line_hub as hub
    me = _me(principal)
    kw: dict[str, Any] = {"title": body.title, "kind": body.kind, "tags": body.tags}
    if body.body is not None:
        kw["body"] = body.body
    if body.clear_project:
        kw["project_id"] = None
    elif body.project_id is not None:
        kw["project_id"] = body.project_id
    with tenant_db(principal) as s:
        return _wi_out(hub.update_item(s, item_id, **kw), me)


@router.put("/workspace/items/{item_id}/sharing", response_model=WorkItemOut)
def put_sharing(item_id: UUID, body: SharingIn, principal=Depends(require("plant:read"))) -> WorkItemOut:
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        return _wi_out(hub.share_item(s, item_id, body.visibility, body.shared_with), me)


@router.get("/workspace/projects", response_model=list[ProjectOut])
def list_projects(principal=Depends(require("plant:read"))) -> list[ProjectOut]:
    from store import line_hub as hub
    with tenant_db(principal) as s:
        return [_pj_out(p) for p in hub.list_projects(s)]


@router.post("/workspace/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, principal=Depends(require("plant:read"))) -> ProjectOut:
    from store import line_hub as hub
    _me(principal)
    with tenant_db(principal) as s:
        return _pj_out(hub.create_project(s, hub.ProjectIn(**body.model_dump())))


@router.get("/workspace/reviews", response_model=ChangeRequestPage)
def my_reviews(principal=Depends(require("plant:read")), today: date = Depends(get_hub_today)) -> ChangeRequestPage:
    """Open change requests I may approve today (routing recomputed, so away mode applies at once)."""
    from store import line_hub as hub
    me = _me(principal)
    out: list[ChangeRequestOut] = []
    with tenant_db(principal) as s:
        crs = hub.list_change_requests(s, status="open", limit=200).items
        by_line: dict[UUID, list[Any]] = {}
        for c in crs:
            if c.line_id not in by_line:
                by_line[c.line_id] = hub.list_stewards(s, c.line_id)
            o = cr_out(c, by_line[c.line_id], today, me)
            if o.can_approve:
                out.append(o)
    return ChangeRequestPage(items=out)


@router.post("/workspace/notes/import", response_model=MoveOut)
def import_notes(body: NotesImportIn, principal=Depends(require("plant:read"))) -> MoveOut:
    from store import line_hub as hub
    _me(principal)
    with tenant_db(principal) as s:
        r = hub.import_personal_notes(s, [hub.PersonalNoteIn(**n.model_dump()) for n in body.notes])
    return MoveOut(created=r.created, skipped=r.skipped, item_ids=r.item_ids)


@router.post("/lines/{line_id}/hub/adopt-suggestions", response_model=MoveOut)
def adopt(line_id: UUID, principal=Depends(require("plant:write"))) -> MoveOut:
    from store import line_hub as hub
    _me(principal)
    with tenant_db(principal) as s:
        r = hub.adopt_suggestions(s, line_id)
    return MoveOut(created=r.created, skipped=r.skipped, item_ids=r.item_ids)


# ---- change requests ------------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/change-requests", response_model=ChangeRequestPage)
def list_crs(line_id: UUID, status: Optional[CrStatus] = None, cursor: Optional[str] = None,
             limit: int = Query(50, ge=1, le=200), principal=Depends(require("plant:read")),
             today: date = Depends(get_hub_today)) -> ChangeRequestPage:
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        stewards = hub.list_stewards(s, line_id)
        page = hub.list_change_requests(s, line_id=line_id, status=status, cursor=cursor, limit=limit)
    return ChangeRequestPage(items=[cr_out(c, stewards, today, me) for c in page.items], next_cursor=page.next_cursor)


@router.post("/lines/{line_id}/change-requests", response_model=ChangeRequestOut, status_code=201)
def open_cr(line_id: UUID, body: ChangeRequestIn, principal=Depends(require("plant:read")),
            today: date = Depends(get_hub_today)) -> ChangeRequestOut:
    """Publish drafts to line main: a change request with a readable diff and a reason, routed for review."""
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        items = [hub.get_item(s, i) for i in body.item_ids]
        safety, matched = _safety([(w.kind, w.title, w.body, w.tags) for w in items])
        stewards = hub.list_stewards(s, line_id)
        r = rr.route_review(_rr_stewards(stewards), author_id=me, safety=safety, today=today)
        cr = hub.open_change_request(s, line_id, item_ids=body.item_ids, title=body.title, reason=body.reason,
                                     author_name=body.your_name, safety=safety, safety_matched=matched,
                                     routing=r.model_dump(), reviewers=[UUID(a) for a in r.approvers])
    log.info("line_hub.open", extra={"event": "line_hub.open", "change_request_id": str(cr.id)})
    return cr_out(cr, stewards, today, me)


@router.get("/change-requests/{cr_id}", response_model=ChangeRequestOut)
def get_cr(cr_id: UUID, principal=Depends(require("plant:read")),
           today: date = Depends(get_hub_today)) -> ChangeRequestOut:
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        cr = hub.get_change_request(s, cr_id)
        return cr_out(cr, hub.list_stewards(s, cr.line_id), today, me)


@router.post("/change-requests/{cr_id}/reviews", response_model=ChangeRequestOut)
def review(cr_id: UUID, body: LineHubReviewIn, principal=Depends(require("plant:read")),
           today: date = Depends(get_hub_today)) -> ChangeRequestOut:
    """Approve (merges into line main as a new released revision), request changes, or comment.

    Approving and requesting changes need a steward ``rules.review_routing`` routes to today."""
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        cr = hub.get_change_request(s, cr_id)
        stewards = hub.list_stewards(s, cr.line_id)
        r = _route(cr, stewards, today)
        mine = next((x for x in stewards if str(x.user_id) == me), None)
        name = (body.your_name or "").strip() or (mine.display_name if mine else "")
        if body.decision != "comment" and not rr.can_approve(r, me):
            why = " ".join(r.reasons) or "A steward of this line reviews it."
            raise HTTPException(403, f"You can't {body.decision.replace('_', ' ')} this change. {why}")
        if not name:
            raise HTTPException(422, "Your name is required to review")
        covering_for = None
        if r.covering == me:
            owner = next((x for x in stewards if x.role == "owner"), None)
            covering_for = owner.display_name if owner else None
        cr = hub.add_review(s, cr_id, body.decision, reviewer_name=name, comment=body.comment,
                            covering_for=covering_for)
        if body.decision == "approve":
            cr = hub.merge(s, cr_id)
    log.info("line_hub.review", extra={"event": "line_hub.review", "change_request_id": str(cr_id),
                                       "decision": body.decision})
    return cr_out(cr, stewards, today, me)


@router.post("/change-requests/{cr_id}/resubmit", response_model=ChangeRequestOut)
def resubmit(cr_id: UUID, body: ResubmitIn, principal=Depends(require("plant:read")),
             today: date = Depends(get_hub_today)) -> ChangeRequestOut:
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        cur = hub.get_change_request(s, cr_id)
        stewards = hub.list_stewards(s, cur.line_id)
        items = [hub.get_item(s, i.workspace_item_id) for i in cur.items if i.workspace_item_id]
        safety, _ = _safety([(w.kind, w.title, w.body, w.tags) for w in items])
        r = rr.route_review(_rr_stewards(stewards), author_id=me, safety=safety or cur.safety, today=today)
        cr = hub.resubmit(s, cr_id, reason=body.reason, routing=r.model_dump(),
                          reviewers=[UUID(a) for a in r.approvers])
    return cr_out(cr, stewards, today, me)


@router.post("/change-requests/{cr_id}/close", response_model=ChangeRequestOut)
def close_cr(cr_id: UUID, body: CloseIn, principal=Depends(require("plant:read")),
             today: date = Depends(get_hub_today)) -> ChangeRequestOut:
    """The author, or a steward of the line, closes a request without merging."""
    from store import line_hub as hub
    me = _me(principal)
    with tenant_db(principal) as s:
        cur = hub.get_change_request(s, cr_id)
        stewards = hub.list_stewards(s, cur.line_id)
        if str(cur.author_id) != me and not any(str(x.user_id) == me for x in stewards):
            raise HTTPException(403, "The author or a steward of the line closes a change request")
        cr = hub.close(s, cr_id, body.reason)
    return cr_out(cr, stewards, today, me)


# ---- handover ---------------------------------------------------------------------------------------------------

def _ho_out(h: Any) -> HandoverOut:
    return HandoverOut(id=h.id, from_user=h.from_user, to_user=h.to_user, to_name=h.to_name, line_id=h.line_id,
                       skipped=h.skipped, reason=h.reason, items_moved=h.items_moved, at=h.at)


@router.get("/line-hub/members/{user_id}/owned", response_model=OwnedList)
def owned(user_id: UUID, principal=Depends(require("plant:read"))) -> OwnedList:
    from store import line_hub as hub
    _me(principal)
    with tenant_db(principal) as s:
        items = hub.owned_by(s, user_id)
        pending = hub.handover_pending(s, user_id)
    return OwnedList(user_id=user_id, items=[OwnedOut(**o.__dict__) for o in items], handover_required=pending)


@router.post("/line-hub/members/{user_id}/handover", response_model=HandoverOut, status_code=201)
def do_handover(user_id: UUID, body: HandoverIn, principal=Depends(require("plant:write"))) -> HandoverOut:
    from store import line_hub as hub
    _me(principal)
    with tenant_db(principal) as s:
        h = hub.handover(s, user_id, body.to_user, to_name=body.to_name, line_id=body.line_id)
    log.info("line_hub.handover", extra={"event": "line_hub.handover", "handover_id": str(h.id)})
    return _ho_out(h)


@router.post("/line-hub/members/{user_id}/handover/skip", response_model=HandoverOut, status_code=201)
def skip(user_id: UUID, body: SkipIn, principal=Depends(require("plant:write"))) -> HandoverOut:
    from store import line_hub as hub
    _me(principal)
    with tenant_db(principal) as s:
        return _ho_out(hub.skip_handover(s, user_id, reason=body.reason))


@router.get("/line-hub/handovers", response_model=list[HandoverOut])
def handovers(user_id: Optional[UUID] = None, principal=Depends(require("plant:read"))) -> list[HandoverOut]:
    from store import line_hub as hub
    with tenant_db(principal) as s:
        return [_ho_out(h) for h in hub.list_handovers(s, from_user=user_id)]


# Old names kept for importers (OpenAPI names are prefixed to avoid collisions).
SuggestIn = LineHubSuggestIn
ReviewIn = LineHubReviewIn
