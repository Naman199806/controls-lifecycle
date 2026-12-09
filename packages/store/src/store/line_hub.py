"""Line Hub (brief 121): line main, personal workspaces, publish with review, stewards, away mode, handover.

* **Line main** is the line's released library content (brief 106 ``library_item`` / ``library_revision``). A merged
  change request becomes a new released revision of a library item, never a second copy. Every tenant member reads
  it (tenant RLS). Each hub kind maps to a library kind and the item carries a ``hub:<kind>`` tag.
* **My workspace**: ``workspace_item`` / ``workspace_project`` rows owned by one person, private or shared with
  named people (read only for them). RLS enforces it: other members, admins included, never read a private item.
* **Publish to line**: ``open_change_request`` snapshots the caller's own items with the main content they change and
  a line diff, so reviewers read the request, not the workspace. ``add_review`` records approve / request changes /
  comment (never by the author); ``merge`` releases each item into the library with the approver's name and the
  request's reason as the change note. ``suggest_edit`` is the same flow from the floor, on one main item.
  Who may approve is a fixed rule (``rules.review_routing``) applied by the caller; this module stores its result.
* **Stewards**: owner, backups, reviewers per line, with away dates and a safety-reviewer flag.
* **Handover**: an admin lists what a person owns and moves it to another member (``line_hub_move`` in 0053; the
  only path that touches another person's workspace). A member who still owns line work can't be removed from the
  tenant until a handover is done or an admin skipped it with a reason (trigger on ``tenant_member``).
* ``adopt_suggestions`` / ``import_personal_notes``: the one-time move of machine-knowledge suggestions and personal
  notes into workspaces (idempotent by source key).

Nothing here decides whether a part is compatible or safe to install. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional, Sequence
from uuid import UUID

from . import library
from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .tenants import TenantForbidden
from .walkdowns import uuid7

KINDS = ("troubleshooting", "sop", "drawing", "fmea", "settings", "contacts", "pm_note", "machine_knowledge", "loto",
         "note")
LIBRARY_KIND = {"troubleshooting": "maintenance", "sop": "procedure", "drawing": "drawing", "fmea": "fmea",
                "settings": "other", "contacts": "other", "pm_note": "maintenance", "machine_knowledge": "other",
                "loto": "procedure", "note": "other"}
FROM_LIBRARY = {"maintenance": "troubleshooting", "procedure": "sop", "drawing": "drawing", "fmea": "fmea",
                "design": "drawing", "fixture": "drawing", "doe": "note", "other": "note"}
ROLES = ("owner", "backup", "reviewer")
VISIBILITY = ("private", "shared")
HORIZONS = ("short", "long")
CR_STATUSES = ("open", "approved", "changes_requested", "merged", "closed")
DECISIONS = ("approve", "request_changes", "comment")
OPEN_STATES = ("open", "changes_requested", "approved")
HUB_TAG = "line-hub"
MAX_BODY = 50000
MAX_ITEMS_PER_CR = 50
MAX_SHARED = 50
MAX_STEWARDS = 30
MAX_SEARCH = 50
MAX_ACTIVITY = 100
MAX_DIFF_LINES = 2000
MAX_NOTES = 500


class LineHubForbidden(TenantForbidden):
    """Only owners and admins list or move another person's line work. Same code as TenantForbidden
    (STORE_FORBIDDEN, 403)."""


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _text(v: Optional[str], name: str, limit: int, *, required: bool = True) -> Optional[str]:
    t = " ".join((v or "").split())
    if not t:
        if required:
            raise _bad(name, f"{name.replace('_', ' ')} is required")
        return None
    if len(t) > limit:
        raise _bad(name, f"{name.replace('_', ' ')} must be at most {limit} characters")
    return t


def _body(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    b = v.replace("\r\n", "\n").strip("\n")
    if len(b) > MAX_BODY:
        raise _bad("body", f"a body is at most {MAX_BODY} characters")
    return b if b.strip() else None


def _tags(v: Sequence[str]) -> list[str]:
    return library._tags(v)  # noqa: SLF001  (same rules as the library the content is released into)


def _like(q: str) -> str:
    return "%" + re.sub(r"([%_\\])", r"\\\1", q.strip()[:100]) + "%"


def _is_member(s: TenantSession, user_id: UUID) -> bool:
    return one_or_none(s, "select 1 from tenant_member where tenant_id = :t and user_id = :u",
                       t=s.tenant_id, u=user_id) is not None


def _require_admin(s: TenantSession) -> None:
    r = one_or_none(s, "select :t in (select my_admin_tenant_ids()) as ok", t=s.tenant_id)
    if r is None or not r.ok:
        raise LineHubForbidden("Only owners and admins hand over another person's line work")


def _shared(visibility: str, shared_with: Sequence[UUID], s: TenantSession) -> list[UUID]:
    if visibility not in VISIBILITY:
        raise _bad("visibility", "visibility must be private or shared")
    people = list(dict.fromkeys(UUID(str(u)) for u in shared_with or ()))
    people = [u for u in people if u != s.user_id]
    if visibility == "private":
        return []
    if not people:
        raise _bad("shared_with", "name at least one person to share with")
    if len(people) > MAX_SHARED:
        raise _bad("shared_with", f"share with at most {MAX_SHARED} people")
    for u in people:
        if not _is_member(s, u):
            raise _bad("shared_with", "everyone you share with must be a member of this company", user_id=str(u))
    return people


def _machine_line(s: TenantSession, machine_id: UUID) -> UUID:
    r = one_or_none(s, "select line_id from machine where id = :id", id=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return r.line_id


# ---- stewards ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class StewardIn:
    user_id: UUID
    role: str
    display_name: str
    safety_reviewer: bool = False
    away_from: Optional[date] = None
    away_until: Optional[date] = None


@dataclass(frozen=True)
class Steward:
    id: UUID
    line_id: UUID
    user_id: UUID
    role: str
    display_name: str
    safety_reviewer: bool
    away_from: Optional[date]
    away_until: Optional[date]
    updated_at: datetime


_ST_COLS = "id, line_id, user_id, role, display_name, safety_reviewer, away_from, away_until, updated_at"
_ROLE_ORDER = "case role when 'owner' then 0 when 'backup' then 1 else 2 end, display_name, id"


def _map_st(r: Any) -> Steward:
    return Steward(id=r.id, line_id=r.line_id, user_id=r.user_id, role=r.role, display_name=r.display_name,
                   safety_reviewer=r.safety_reviewer, away_from=r.away_from, away_until=r.away_until,
                   updated_at=r.updated_at)


def list_stewards(s: TenantSession, line_id: UUID) -> list[Steward]:
    return [_map_st(r) for r in rows(s, f"select {_ST_COLS} from line_steward where line_id = :l "
                                        f"order by {_ROLE_ORDER} limit :n", l=line_id, n=MAX_STEWARDS)]


def stewardships(s: TenantSession, user_id: UUID) -> list[Steward]:
    return [_map_st(r) for r in rows(s, f"select {_ST_COLS} from line_steward where user_id = :u "
                                        "order by line_id limit 500", u=user_id)]


def set_stewards(s: TenantSession, line_id: UUID, items: Sequence[StewardIn]) -> list[Steward]:
    """Replace the line's steward list. One owner at most, one role per person, every steward a member.

    A list without a backup is saved (the caller shows ``rules.review_routing.NO_BACKUP`` until one is set)."""
    require_visible(s, "line", line_id)
    if len(items) > MAX_STEWARDS:
        raise _bad("stewards", f"at most {MAX_STEWARDS} stewards per line")
    if sum(1 for i in items if i.role == "owner") > 1:
        raise _bad("role", "a line has one owner")
    seen: set[UUID] = set()
    for i in items:
        if i.role not in ROLES:
            raise _bad("role", "role must be owner, backup or reviewer", allowed=list(ROLES))
        uid = UUID(str(i.user_id))
        if uid in seen:
            raise _bad("user_id", "a person has one steward role per line", user_id=str(uid))
        seen.add(uid)
        if not _is_member(s, uid):
            raise _bad("user_id", "a steward must be a member of this company", user_id=str(uid))
        if i.away_from and i.away_until and i.away_until < i.away_from:
            raise _bad("away_until", "away until is before away from")
    execute(s, "delete from line_steward where line_id = :l", l=line_id)
    for i in items:
        execute(s, "insert into line_steward (id, tenant_id, line_id, user_id, role, display_name, safety_reviewer, "
                   "away_from, away_until) values (:id, :t, :l, :u, :r, :n, :sf, :af, :au)",
                id=uuid7(), t=s.tenant_id, l=line_id, u=UUID(str(i.user_id)), r=i.role,
                n=_text(i.display_name, "display_name", 120), sf=bool(i.safety_reviewer), af=i.away_from,
                au=i.away_until)
    return list_stewards(s, line_id)


def set_away(s: TenantSession, line_id: UUID, user_id: UUID, away_from: Optional[date],
             away_until: Optional[date]) -> Steward:
    """Set (or clear, with two Nones) a steward's away dates. Inclusive."""
    if away_from and away_until and away_until < away_from:
        raise _bad("away_until", "away until is before away from")
    r = one_or_none(s, f"update line_steward set away_from = :af, away_until = :au, updated_at = now() "
                       f"where line_id = :l and user_id = :u returning {_ST_COLS}",
                    af=away_from, au=away_until, l=line_id, u=user_id)
    if r is None:
        raise StoreNotFound("this person is not a steward of the line",
                            details={"table": "line_steward", "line_id": str(line_id)})
    return _map_st(r)


# ---- workspace --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ProjectIn:
    title: str
    line_id: Optional[UUID] = None
    horizon: str = "short"
    visibility: str = "private"
    shared_with: Sequence[UUID] = ()


@dataclass(frozen=True)
class Project:
    id: UUID
    owner_id: UUID
    line_id: Optional[UUID]
    title: str
    horizon: str
    visibility: str
    shared_with: list[UUID]
    item_count: int
    created_at: datetime
    updated_at: datetime


_PJ_SELECT = ("select p.id, p.owner_id, p.line_id, p.title, p.horizon, p.visibility, p.shared_with, p.created_at, "
              "p.updated_at, (select count(*) from workspace_item w where w.project_id = p.id) as item_count "
              "from workspace_project p")


def _map_pj(r: Any) -> Project:
    return Project(id=r.id, owner_id=r.owner_id, line_id=r.line_id, title=r.title, horizon=r.horizon,
                   visibility=r.visibility, shared_with=list(r.shared_with or []), item_count=int(r.item_count or 0),
                   created_at=r.created_at, updated_at=r.updated_at)


def create_project(s: TenantSession, p: ProjectIn) -> Project:
    if p.horizon not in HORIZONS:
        raise _bad("horizon", "horizon must be short or long")
    if p.line_id is not None:
        require_visible(s, "line", p.line_id)
    pid = uuid7()
    execute(s, "insert into workspace_project (id, tenant_id, owner_id, line_id, title, horizon, visibility, "
               "shared_with) values (:id, :t, :u, :l, :title, :h, :v, :sw)",
            id=pid, t=s.tenant_id, u=s.user_id, l=p.line_id, title=_text(p.title, "title", 200), h=p.horizon,
            v=p.visibility, sw=_shared(p.visibility, p.shared_with, s))
    return get_project(s, pid)


def get_project(s: TenantSession, project_id: UUID) -> Project:
    r = one_or_none(s, f"{_PJ_SELECT} where p.id = :id", id=project_id)
    if r is None:
        raise StoreNotFound(f"project {project_id} not found", details={"table": "workspace_project"})
    return _map_pj(r)


def list_projects(s: TenantSession) -> list[Project]:
    return [_map_pj(r) for r in rows(s, f"{_PJ_SELECT} order by p.id desc limit 200")]


@dataclass(frozen=True)
class WorkItemIn:
    kind: str
    title: str
    body: Optional[str] = None
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    project_id: Optional[UUID] = None
    file_ref: Optional[str] = None
    filename: Optional[str] = None
    media_type: Optional[str] = None
    size_bytes: Optional[int] = None
    sha256: Optional[str] = None
    tags: Sequence[str] = ()
    visibility: str = "private"
    shared_with: Sequence[UUID] = ()


@dataclass(frozen=True)
class WorkItem:
    id: UUID
    owner_id: UUID
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    project_id: Optional[UUID]
    kind: str
    title: str
    body: Optional[str]
    file_ref: Optional[str]
    filename: Optional[str]
    media_type: Optional[str]
    size_bytes: Optional[int]
    sha256: Optional[str]
    tags: list[str]
    visibility: str
    shared_with: list[UUID]
    status: str
    library_item_id: Optional[UUID]
    source: str
    created_at: datetime
    updated_at: datetime
    open_change_request_id: Optional[UUID] = None


_WI_COLS = ("id, owner_id, line_id, machine_id, project_id, kind, title, body, file_ref, filename, media_type, "
            "size_bytes, sha256, tags, visibility, shared_with, status, library_item_id, source, created_at, updated_at")
_WI_OPEN_CR = ("(select ci.change_request_id from change_request_item ci join change_request c "
               "on c.id = ci.change_request_id where ci.workspace_item_id = workspace_item.id "
               "and c.status in ('open', 'changes_requested', 'approved') order by c.id desc limit 1) as open_cr")


def _map_wi(r: Any) -> WorkItem:
    return WorkItem(id=r.id, owner_id=r.owner_id, line_id=r.line_id, machine_id=r.machine_id,
                    project_id=r.project_id, kind=r.kind, title=r.title, body=r.body, file_ref=r.file_ref,
                    filename=r.filename, media_type=r.media_type, size_bytes=r.size_bytes, sha256=r.sha256,
                    tags=list(r.tags or []), visibility=r.visibility, shared_with=list(r.shared_with or []),
                    status=r.status, library_item_id=r.library_item_id, source=r.source, created_at=r.created_at,
                    updated_at=r.updated_at, open_change_request_id=getattr(r, "open_cr", None))


def _place(s: TenantSession, line_id: Optional[UUID], machine_id: Optional[UUID]) -> Optional[UUID]:
    if line_id is not None:
        require_visible(s, "line", line_id)
    if machine_id is not None:
        ml = _machine_line(s, machine_id)
        if line_id is not None and ml != line_id:
            raise _bad("machine_id", "the machine is not on this line", line_id=str(line_id))
        return ml
    return line_id


def create_item(s: TenantSession, p: WorkItemIn, *, source: str = "workspace", source_key: Optional[str] = None,
                library_item_id: Optional[UUID] = None) -> WorkItem:
    if p.kind not in KINDS:
        raise _bad("kind", "unknown kind", allowed=list(KINDS))
    title = _text(p.title, "title", 300)
    body = _body(p.body)
    if body is None and not p.file_ref:
        raise _bad("body", "a draft needs text or a file")
    if p.sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", p.sha256):
        raise _bad("sha256", "sha256 must be 64 lowercase hex characters")
    line_id = _place(s, p.line_id, p.machine_id)
    if p.project_id is not None:
        get_project(s, p.project_id)
    iid = uuid7()
    execute(s, "insert into workspace_item (id, tenant_id, owner_id, line_id, machine_id, project_id, kind, title, "
               "body, file_ref, filename, media_type, size_bytes, sha256, tags, visibility, shared_with, source, "
               "source_key, library_item_id) values (:id, :t, :u, :l, :m, :p, :k, :title, :b, :f, :fn, :mt, :sz, "
               ":sha, :tags, :v, :sw, :src, :sk, :lib)",
            id=iid, t=s.tenant_id, u=s.user_id, l=line_id, m=p.machine_id, p=p.project_id, k=p.kind, title=title,
            b=body, f=p.file_ref, fn=(p.filename or None) and p.filename[:255],
            mt=(p.media_type or None) and p.media_type[:120], sz=p.size_bytes, sha=p.sha256, tags=_tags(p.tags),
            v=p.visibility, sw=_shared(p.visibility, p.shared_with, s), src=source, sk=source_key,
            lib=library_item_id)
    return get_item(s, iid)


def get_item(s: TenantSession, item_id: UUID) -> WorkItem:
    r = one_or_none(s, f"select {_WI_COLS}, {_WI_OPEN_CR} from workspace_item where id = :id", id=item_id)
    if r is None:
        raise StoreNotFound(f"workspace item {item_id} not found", details={"table": "workspace_item"})
    return _map_wi(r)


_UNSET: Any = object()


def update_item(s: TenantSession, item_id: UUID, *, title: Optional[str] = None, body: Any = _UNSET,
                kind: Optional[str] = None, tags: Optional[Sequence[str]] = None, project_id: Any = _UNSET,
                machine_id: Any = _UNSET) -> WorkItem:
    """Edit your own draft. Editing a published item makes it a draft again (the next publish is a new revision)."""
    cur = get_item(s, item_id)
    if cur.owner_id != s.user_id:
        raise StoreNotFound(f"workspace item {item_id} not found", details={"table": "workspace_item"})
    if kind is not None and kind not in KINDS:
        raise _bad("kind", "unknown kind", allowed=list(KINDS))
    new_body = cur.body if body is _UNSET else _body(body)
    if new_body is None and not cur.file_ref:
        raise _bad("body", "a draft needs text or a file")
    pid = cur.project_id if project_id is _UNSET else project_id
    if project_id is not _UNSET and pid is not None:
        get_project(s, pid)
    mid = cur.machine_id if machine_id is _UNSET else machine_id
    line_id = _place(s, cur.line_id, mid) if machine_id is not _UNSET else cur.line_id
    n = execute(s, "update workspace_item set title = :title, body = :b, kind = :k, tags = :tags, project_id = :p, "
                   "machine_id = :m, line_id = :l, status = case when status = 'published' then 'draft' else status end, "
                   "updated_at = now() where id = :id",
                id=item_id, title=_text(title, "title", 300) if title is not None else cur.title, b=new_body,
                k=kind or cur.kind, tags=_tags(tags) if tags is not None else cur.tags, p=pid, m=mid, l=line_id)
    if n == 0:
        raise StoreNotFound(f"workspace item {item_id} not found", details={"table": "workspace_item"})
    return get_item(s, item_id)


def share_item(s: TenantSession, item_id: UUID, visibility: str, shared_with: Sequence[UUID]) -> WorkItem:
    cur = get_item(s, item_id)
    if cur.owner_id != s.user_id:
        raise StoreNotFound(f"workspace item {item_id} not found", details={"table": "workspace_item"})
    execute(s, "update workspace_item set visibility = :v, shared_with = :sw, updated_at = now() where id = :id",
            id=item_id, v=visibility, sw=_shared(visibility, shared_with, s))
    return get_item(s, item_id)


def list_items(s: TenantSession, *, mine_only: bool = False, line_id: Optional[UUID] = None,
               project_id: Optional[UUID] = None, status: Optional[str] = None, q: Optional[str] = None,
               cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[WorkItem]:
    """Your workspace (and what others shared with you, unless ``mine_only``), newest last by id."""
    where: list[str] = []
    params: dict[str, Any] = {}
    if mine_only:
        where.append("owner_id = :me")
        params["me"] = s.user_id
    if line_id is not None:
        where.append("line_id = :l")
        params["l"] = line_id
    if project_id is not None:
        where.append("project_id = :p")
        params["p"] = project_id
    if status:
        where.append("status = :st")
        params["st"] = status
    if q and q.strip():
        where.append("(title ilike :q or body ilike :q)")
        params["q"] = _like(q)
    page = paged_by_id(s, "workspace_item", "select id from workspace_item", where, params, cursor, limit,
                       lambda r: r.id)
    return Page(items=[get_item(s, i) for i in page.items], next_cursor=page.next_cursor)


def branch_from_main(s: TenantSession, library_item_id: UUID) -> WorkItem:
    """Copy a line-main item's released text into your workspace as a draft linked to it (edit, then publish)."""
    m = main_item(s, library_item_id)
    if m.body is None and m.file_ref is None:
        raise _bad("library_item_id", "this item has no released content to edit")
    return create_item(s, WorkItemIn(kind=m.kind, title=m.title, body=m.body, line_id=m.line_id,
                                     machine_id=m.machine_id, file_ref=m.file_ref, filename=m.filename,
                                     media_type=m.media_type, tags=[t for t in m.tags if not t.startswith("hub:")
                                                                     and t != HUB_TAG]),
                       library_item_id=library_item_id)


# ---- diffs ---------------------------------------------------------------------------------------------

def line_diff(before: Optional[str], after: Optional[str]) -> list[dict[str, str]]:
    """A readable line diff: ``{"op": "+"|"-"|" ", "text": ...}`` (unchanged lines kept for context, bounded)."""
    a = (before or "").split("\n") if before else []
    b = (after or "").split("\n") if after else []
    out: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag == "equal":
            out += [{"op": " ", "text": t} for t in a[i1:i2]]
            continue
        out += [{"op": "-", "text": t} for t in a[i1:i2]]
        out += [{"op": "+", "text": t} for t in b[j1:j2]]
    return out[:MAX_DIFF_LINES]


def _summary(items: Sequence[dict[str, Any]]) -> dict[str, int]:
    return {"items": len(items), "new": sum(1 for i in items if i["library_item_id"] is None),
            "added": sum(1 for i in items for d in i["diff"] if d["op"] == "+"),
            "removed": sum(1 for i in items for d in i["diff"] if d["op"] == "-")}


# ---- change requests ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class CrItem:
    id: UUID
    workspace_item_id: Optional[UUID]
    library_item_id: Optional[UUID]
    machine_id: Optional[UUID]
    kind: str
    title: str
    body: Optional[str]
    file_ref: Optional[str]
    filename: Optional[str]
    before_body: Optional[str]
    before_revision_id: Optional[UUID]
    diff: list[dict[str, str]]
    revision_id: Optional[UUID]
    tags: list[str] = field(default_factory=list)
    media_type: Optional[str] = None
    size_bytes: Optional[int] = None
    sha256: Optional[str] = None


@dataclass(frozen=True)
class Review:
    id: UUID
    reviewer_id: Optional[UUID]
    reviewer_name: str
    decision: str
    comment: Optional[str]
    covering_for: Optional[str]
    created_at: datetime


@dataclass(frozen=True)
class ChangeRequest:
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
    reviewers: list[UUID]
    routing: dict[str, Any]
    diff_summary: dict[str, int]
    approved_by: Optional[UUID]
    approver_name: Optional[str]
    covering_for: Optional[str]
    merged_by: Optional[UUID]
    merged_at: Optional[datetime]
    closed_reason: Optional[str]
    created_at: datetime
    updated_at: datetime
    items: list[CrItem] = field(default_factory=list)
    reviews: list[Review] = field(default_factory=list)


_CR_COLS = ("id, line_id, author_id, author_name, title, reason, target, source, status, safety, safety_matched, "
            "reviewers, routing, diff_summary, approved_by, approver_name, covering_for, merged_by, merged_at, "
            "closed_reason, created_at, updated_at")
_CI_COLS = ("id, workspace_item_id, library_item_id, machine_id, kind, title, body, file_ref, filename, media_type, "
            "size_bytes, sha256, tags, before_body, before_revision_id, diff, revision_id")


def _jsonv(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _map_cr(r: Any, items: Optional[list[CrItem]] = None, reviews: Optional[list[Review]] = None) -> ChangeRequest:
    return ChangeRequest(id=r.id, line_id=r.line_id, author_id=r.author_id, author_name=r.author_name, title=r.title,
                         reason=r.reason, target=r.target, source=r.source, status=r.status, safety=r.safety,
                         safety_matched=list(r.safety_matched or []), reviewers=list(r.reviewers or []),
                         routing=_jsonv(r.routing, {}), diff_summary=_jsonv(r.diff_summary, {}),
                         approved_by=r.approved_by, approver_name=r.approver_name, covering_for=r.covering_for,
                         merged_by=r.merged_by, merged_at=r.merged_at, closed_reason=r.closed_reason,
                         created_at=r.created_at, updated_at=r.updated_at, items=items or [], reviews=reviews or [])


def _map_ci(r: Any) -> CrItem:
    return CrItem(id=r.id, workspace_item_id=r.workspace_item_id, library_item_id=r.library_item_id,
                  machine_id=r.machine_id, kind=r.kind, title=r.title, body=r.body, file_ref=r.file_ref,
                  filename=r.filename, before_body=r.before_body, before_revision_id=r.before_revision_id,
                  diff=_jsonv(r.diff, []), revision_id=r.revision_id, tags=list(r.tags or []),
                  media_type=r.media_type, size_bytes=r.size_bytes, sha256=r.sha256)


def get_change_request(s: TenantSession, cr_id: UUID) -> ChangeRequest:
    r = one_or_none(s, f"select {_CR_COLS} from change_request where id = :id", id=cr_id)
    if r is None:
        raise StoreNotFound(f"change request {cr_id} not found", details={"table": "change_request"})
    items = [_map_ci(x) for x in rows(s, f"select {_CI_COLS} from change_request_item where change_request_id = :c "
                                         "order by position, id", c=cr_id)]
    reviews = [Review(id=x.id, reviewer_id=x.reviewer_id, reviewer_name=x.reviewer_name, decision=x.decision,
                      comment=x.comment, covering_for=x.covering_for, created_at=x.created_at)
               for x in rows(s, "select id, reviewer_id, reviewer_name, decision, comment, covering_for, created_at "
                                "from change_request_review where change_request_id = :c order by id", c=cr_id)]
    return _map_cr(r, items, reviews)


def list_change_requests(s: TenantSession, *, line_id: Optional[UUID] = None, status: Optional[str | Sequence[str]] = None,
                         author_id: Optional[UUID] = None, reviewer_id: Optional[UUID] = None,
                         cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[ChangeRequest]:
    where: list[str] = []
    params: dict[str, Any] = {}
    if line_id is not None:
        where.append("line_id = :l")
        params["l"] = line_id
    if status:
        sts = [status] if isinstance(status, str) else list(status)
        if any(x not in CR_STATUSES for x in sts):
            raise _bad("status", "unknown status", allowed=list(CR_STATUSES))
        where.append("status = any(:sts)")
        params["sts"] = sts
    if author_id is not None:
        where.append("author_id = :a")
        params["a"] = author_id
    if reviewer_id is not None:
        where.append(":rv = any(reviewers)")
        params["rv"] = reviewer_id
    page = paged_by_id(s, "change_request", "select id from change_request", where, params, cursor, limit,
                       lambda r: r.id)
    return Page(items=[get_change_request(s, i) for i in page.items], next_cursor=page.next_cursor)


def _released(s: TenantSession, library_item_id: UUID) -> tuple[Optional[str], Optional[UUID]]:
    r = one_or_none(s, "select r.id, r.body from library_item x join library_revision r on r.id = x.current_revision_id "
                       "where x.id = :i", i=library_item_id)
    if r is None:
        return None, None
    body = _jsonv(r.body, None)
    return (body.get("text") if isinstance(body, dict) else None), r.id


def _snapshot(s: TenantSession, cr_id: UUID, items: Sequence[dict[str, Any]]) -> None:
    execute(s, "delete from change_request_item where change_request_id = :c", c=cr_id)
    for pos, it in enumerate(items):
        execute(s, "insert into change_request_item (id, tenant_id, change_request_id, workspace_item_id, "
                   "library_item_id, machine_id, kind, title, body, file_ref, filename, media_type, size_bytes, sha256, "
                   "tags, before_body, before_revision_id, diff, position) values (:id, :t, :c, :w, :lib, :m, :k, "
                   ":title, :b, :f, :fn, :mt, :sz, :sha, :tags, :bb, :br, cast(:d as jsonb), :pos)",
                id=uuid7(), t=s.tenant_id, c=cr_id, w=it["workspace_item_id"], lib=it["library_item_id"],
                m=it["machine_id"], k=it["kind"], title=it["title"], b=it["body"], f=it["file_ref"],
                fn=it["filename"], mt=it["media_type"], sz=it["size_bytes"], sha=it["sha256"], tags=it["tags"],
                bb=it["before_body"], br=it["before_revision_id"], d=json.dumps(it["diff"]), pos=pos)


def _from_workspace(s: TenantSession, line_id: UUID, item_ids: Sequence[UUID], *,
                    allow_cr: Optional[UUID] = None) -> list[dict[str, Any]]:
    ids = list(dict.fromkeys(UUID(str(i)) for i in item_ids))
    if not ids:
        raise _bad("item_ids", "pick at least one item to publish")
    if len(ids) > MAX_ITEMS_PER_CR:
        raise _bad("item_ids", f"publish at most {MAX_ITEMS_PER_CR} items at once")
    out: list[dict[str, Any]] = []
    for iid in ids:
        w = get_item(s, iid)
        if w.owner_id != s.user_id:
            raise _bad("item_ids", "you can publish only your own drafts", item_id=str(iid))
        if w.line_id is not None and w.line_id != line_id:
            raise _bad("item_ids", "this draft belongs to another line", item_id=str(iid))
        if w.open_change_request_id is not None and w.open_change_request_id != allow_cr:
            raise StoreInvalidTransition("this draft is already waiting for review",
                                         details={"change_request_id": str(w.open_change_request_id)})
        before, before_rev = _released(s, w.library_item_id) if w.library_item_id else (None, None)
        out.append({"workspace_item_id": w.id, "library_item_id": w.library_item_id, "machine_id": w.machine_id,
                    "kind": w.kind, "title": w.title, "body": w.body, "file_ref": w.file_ref, "filename": w.filename,
                    "media_type": w.media_type, "size_bytes": w.size_bytes, "sha256": w.sha256, "tags": w.tags,
                    "before_body": before, "before_revision_id": before_rev, "diff": line_diff(before, w.body)})
    return out


def _routing_json(routing: Optional[dict[str, Any]]) -> str:
    return json.dumps(routing or {}, default=str)


def open_change_request(s: TenantSession, line_id: UUID, *, item_ids: Sequence[UUID], title: str, reason: str,
                        author_name: str, safety: bool = False, safety_matched: Sequence[str] = (),
                        routing: Optional[dict[str, Any]] = None, reviewers: Sequence[UUID] = ()) -> ChangeRequest:
    """Publish your drafts to line main: a change request with a snapshot of each item and its diff."""
    require_visible(s, "line", line_id)
    items = _from_workspace(s, line_id, item_ids)
    cid = uuid7()
    execute(s, "insert into change_request (id, tenant_id, line_id, author_id, author_name, title, reason, safety, "
               "safety_matched, reviewers, routing, diff_summary) values (:id, :t, :l, :u, :an, :title, :r, :sf, :sm, "
               ":rv, cast(:rt as jsonb), cast(:ds as jsonb))",
            id=cid, t=s.tenant_id, l=line_id, u=s.user_id, an=_text(author_name, "author_name", 120),
            title=_text(title, "title", 300), r=_text(reason, "reason", 2000), sf=bool(safety),
            sm=list(safety_matched)[:20], rv=list(reviewers), rt=_routing_json(routing),
            ds=json.dumps(_summary(items)))
    _snapshot(s, cid, items)
    execute(s, "update workspace_item set status = 'in_review', line_id = coalesce(line_id, :l), updated_at = now() "
               "where id = any(:ids)", l=line_id, ids=[i["workspace_item_id"] for i in items])
    return get_change_request(s, cid)


def suggest_edit(s: TenantSession, library_item_id: UUID, *, body: str, reason: str, author_name: str,
                 title: Optional[str] = None, safety: bool = False, safety_matched: Sequence[str] = (),
                 routing: Optional[dict[str, Any]] = None, reviewers: Sequence[UUID] = ()) -> ChangeRequest:
    """Maintenance suggests an edit to a line-main item from the floor: a change request, reviewed like any other."""
    m = main_item(s, library_item_id)
    new = _body(body)
    if new is None:
        raise _bad("body", "the suggested text is required")
    diff = line_diff(m.body, new)
    item = {"workspace_item_id": None, "library_item_id": m.id, "machine_id": m.machine_id, "kind": m.kind,
            "title": m.title, "body": new, "file_ref": None, "filename": None, "media_type": None, "size_bytes": None,
            "sha256": None, "tags": [t for t in m.tags if t != HUB_TAG and not t.startswith("hub:")],
            "before_body": m.body, "before_revision_id": m.revision_id, "diff": diff}
    cid = uuid7()
    execute(s, "insert into change_request (id, tenant_id, line_id, author_id, author_name, title, reason, source, "
               "safety, safety_matched, reviewers, routing, diff_summary) values (:id, :t, :l, :u, :an, :title, :r, "
               "'floor_suggestion', :sf, :sm, :rv, cast(:rt as jsonb), cast(:ds as jsonb))",
            id=cid, t=s.tenant_id, l=m.line_id, u=s.user_id, an=_text(author_name, "author_name", 120),
            title=_text(title or f"Suggested edit: {m.title}", "title", 300), r=_text(reason, "reason", 2000),
            sf=bool(safety), sm=list(safety_matched)[:20], rv=list(reviewers), rt=_routing_json(routing),
            ds=json.dumps(_summary([item])))
    _snapshot(s, cid, [item])
    return get_change_request(s, cid)


def set_routing(s: TenantSession, cr_id: UUID, routing: dict[str, Any], reviewers: Sequence[UUID]) -> ChangeRequest:
    """Re-route an open request (an owner went away or came back)."""
    execute(s, "update change_request set routing = cast(:rt as jsonb), reviewers = :rv, updated_at = now() "
               "where id = :id and status in ('open', 'changes_requested')",
            id=cr_id, rt=_routing_json(routing), rv=list(reviewers))
    return get_change_request(s, cr_id)


def add_review(s: TenantSession, cr_id: UUID, decision: str, *, reviewer_name: str, comment: Optional[str] = None,
               covering_for: Optional[str] = None) -> ChangeRequest:
    """Approve, request changes or comment. The caller checked the reviewer with ``rules.review_routing``."""
    cr = get_change_request(s, cr_id)
    if decision not in DECISIONS:
        raise _bad("decision", "decision must be approve, request_changes or comment", allowed=list(DECISIONS))
    if decision != "comment" and cr.author_id == s.user_id:
        raise StoreInvalidTransition("you can't review your own change; a steward reviews it",
                                     details={"status": cr.status})
    allowed = ("open", "changes_requested", "approved") if decision == "comment" else ("open",)
    if cr.status not in allowed:
        raise StoreInvalidTransition(f"this change request is {cr.status.replace('_', ' ')}",
                                     details={"status": cr.status, "allowed": list(allowed)})
    name = _text(reviewer_name, "reviewer_name", 120)
    note = _text(comment, "comment", 2000, required=decision == "request_changes")
    cover = _text(covering_for, "covering_for", 120, required=False)
    execute(s, "insert into change_request_review (id, tenant_id, change_request_id, reviewer_id, reviewer_name, "
               "decision, comment, covering_for) values (:id, :t, :c, :u, :n, :d, :cm, :cv)",
            id=uuid7(), t=s.tenant_id, c=cr_id, u=s.user_id, n=name, d=decision, cm=note, cv=cover)
    if decision == "approve":
        execute(s, "update change_request set status = 'approved', approved_by = :u, approver_name = :n, "
                   "covering_for = :cv, updated_at = now() where id = :id", id=cr_id, u=s.user_id, n=name, cv=cover)
    elif decision == "request_changes":
        execute(s, "update change_request set status = 'changes_requested', updated_at = now() where id = :id",
                id=cr_id)
        _workspace_status(s, cr, "draft")
    return get_change_request(s, cr_id)


def _workspace_status(s: TenantSession, cr: ChangeRequest, status: str) -> None:
    """The author's drafts in this request change status even when a reviewer decides (0053 function; RLS would
    otherwise keep a reviewer from touching another person's workspace)."""
    if any(i.workspace_item_id is not None for i in cr.items):
        execute(s, "select line_hub_item_status(:c, :st)", c=cr.id, st=status)


def merge(s: TenantSession, cr_id: UUID) -> ChangeRequest:
    """Merge an approved request into line main: each item becomes a released library revision."""
    cr = get_change_request(s, cr_id)
    if cr.status != "approved" or not cr.approver_name:
        raise StoreInvalidTransition("only an approved change request is merged",
                                     details={"status": cr.status, "allowed": ["approved"]})
    for it in cr.items:
        lib_id = it.library_item_id
        if lib_id is None:
            lib = library.create_item(s, library.ItemIn(line_id=cr.line_id, kind=LIBRARY_KIND.get(it.kind, "other"),
                                                        title=it.title, machine_id=it.machine_id,
                                                        tags=[HUB_TAG, f"hub:{it.kind}", *it.tags][:20]))
            lib_id = lib.id
        elif it.title:
            library.update_item(s, lib_id, title=it.title)
        rev = library.add_revision(s, lib_id, library.RevisionIn(
            file_ref=it.file_ref, filename=it.filename, media_type=it.media_type, size_bytes=it.size_bytes,
            sha256=it.sha256, body=None if it.body is None else {"format": "text", "text": it.body, "hub_kind": it.kind,
                                                                 "change_request_id": str(cr.id)},
            change_note=cr.reason))
        library.release_revision(s, rev.id, approver_name=cr.approver_name)
        execute(s, "update change_request_item set library_item_id = :lib, revision_id = :r where id = :id",
                lib=lib_id, r=rev.id, id=it.id)
    execute(s, "update change_request set status = 'merged', merged_by = :u, merged_at = now(), updated_at = now() "
               "where id = :id", id=cr_id, u=s.user_id)
    execute(s, "select line_hub_items_published(:c)", c=cr_id)
    return get_change_request(s, cr_id)


def resubmit(s: TenantSession, cr_id: UUID, *, reason: Optional[str] = None, routing: Optional[dict[str, Any]] = None,
             reviewers: Sequence[UUID] = ()) -> ChangeRequest:
    """The author re-snapshots their drafts after changes were requested; the request is open again."""
    cr = get_change_request(s, cr_id)
    if cr.author_id != s.user_id:
        raise StoreInvalidTransition("only the author resubmits a change request", details={"status": cr.status})
    if cr.status not in ("changes_requested", "open") or cr.source != "workspace":
        raise StoreInvalidTransition(f"this change request is {cr.status.replace('_', ' ')}",
                                     details={"status": cr.status, "allowed": ["changes_requested", "open"]})
    items = _from_workspace(s, cr.line_id, [i.workspace_item_id for i in cr.items if i.workspace_item_id], allow_cr=cr_id)
    _snapshot(s, cr_id, items)
    execute(s, "update change_request set status = 'open', reason = :r, routing = cast(:rt as jsonb), reviewers = :rv, "
               "diff_summary = cast(:ds as jsonb), updated_at = now() where id = :id",
            id=cr_id, r=_text(reason, "reason", 2000) if reason else cr.reason,
            rt=_routing_json(routing or cr.routing), rv=list(reviewers) or cr.reviewers, ds=json.dumps(_summary(items)))
    execute(s, "update workspace_item set status = 'in_review', updated_at = now() where id = any(:ids)",
            ids=[i["workspace_item_id"] for i in items])
    return get_change_request(s, cr_id)


def close(s: TenantSession, cr_id: UUID, reason: str) -> ChangeRequest:
    """The author (or a steward) closes a request without merging; drafts go back to the workspace."""
    cr = get_change_request(s, cr_id)
    if cr.status not in OPEN_STATES:
        raise StoreInvalidTransition(f"this change request is {cr.status}", details={"status": cr.status})
    execute(s, "update change_request set status = 'closed', closed_reason = :r, updated_at = now() where id = :id",
            id=cr_id, r=_text(reason, "reason", 2000))
    _workspace_status(s, cr, "draft")
    return get_change_request(s, cr_id)


# ---- line main ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class MainRevision:
    revision_id: UUID
    label: str
    approver_name: Optional[str]
    change_note: Optional[str]
    released_at: Optional[datetime]
    status: str


@dataclass(frozen=True)
class MainItem:
    id: UUID                       # library item id
    line_id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    kind: str
    title: str
    tags: list[str]
    body: Optional[str]
    file_ref: Optional[str]
    filename: Optional[str]
    media_type: Optional[str]
    revision_id: UUID
    label: str
    approver_name: Optional[str]
    change_note: Optional[str]
    released_at: Optional[datetime]
    history: list[MainRevision] = field(default_factory=list)


_MAIN_SELECT = """
select x.id, x.line_id, x.machine_id, m.name as machine_name, x.kind as lib_kind, x.title, x.tags,
       r.id as revision_id, r.label, r.body, r.file_ref, r.filename, r.media_type, r.approver_name, r.change_note,
       r.released_at
from library_item x
join library_revision r on r.id = x.current_revision_id
left join machine m on m.id = x.machine_id
"""


def _hub_kind(lib_kind: str, tags: Sequence[str]) -> str:
    for t in tags or ():
        if t.startswith("hub:") and t[4:] in KINDS:
            return t[4:]
    return FROM_LIBRARY.get(lib_kind, "note")


def _map_main(r: Any, history: Optional[list[MainRevision]] = None) -> MainItem:
    body = _jsonv(r.body, None)
    return MainItem(id=r.id, line_id=r.line_id, machine_id=r.machine_id, machine_name=r.machine_name,
                    kind=_hub_kind(r.lib_kind, r.tags), title=r.title, tags=list(r.tags or []),
                    body=body.get("text") if isinstance(body, dict) else None, file_ref=r.file_ref,
                    filename=r.filename, media_type=r.media_type, revision_id=r.revision_id, label=r.label,
                    approver_name=r.approver_name, change_note=r.change_note, released_at=r.released_at,
                    history=history or [])


def line_main(s: TenantSession, line_id: UUID, *, kind: Optional[str] = None, q: Optional[str] = None,
              machine_id: Optional[UUID] = None, cursor: Optional[str] = None,
              limit: Optional[int] = None) -> Page[MainItem]:
    """The line's official content: every library item with a released revision. Readable by every member."""
    require_visible(s, "line", line_id)
    where = ["line_id = :l", "current_revision_id is not null"]
    params: dict[str, Any] = {"l": line_id}
    if kind:
        if kind not in KINDS:
            raise _bad("kind", "unknown kind", allowed=list(KINDS))
        where.append("(:hk = any(tags) or (not exists (select 1 from unnest(tags) t where t like 'hub:%') "
                     "and kind = any(:lk)))")
        params["hk"] = f"hub:{kind}"
        params["lk"] = [k for k, v in FROM_LIBRARY.items() if v == kind]
    if machine_id is not None:
        where.append("machine_id = :m")
        params["m"] = machine_id
    if q and q.strip():
        where.append("(title ilike :q or exists (select 1 from library_revision r where r.id = current_revision_id "
                     "and r.body->>'text' ilike :q))")
        params["q"] = _like(q)
    page = paged_by_id(s, "line_main", "select id from library_item", where, params, cursor, limit, lambda r: r.id)
    got = {r.id: _map_main(r) for r in rows(s, f"{_MAIN_SELECT} where x.id = any(:ids)", ids=list(page.items))} \
        if page.items else {}
    return Page(items=[got[i] for i in page.items if i in got], next_cursor=page.next_cursor)


def main_item(s: TenantSession, library_item_id: UUID) -> MainItem:
    r = one_or_none(s, f"{_MAIN_SELECT} where x.id = :id", id=library_item_id)
    if r is None:
        raise StoreNotFound(f"line main item {library_item_id} not found",
                            details={"table": "library_item", "id": str(library_item_id)})
    hist = [MainRevision(revision_id=h.id, label=h.label, approver_name=h.approver_name, change_note=h.change_note,
                         released_at=h.released_at, status=h.status)
            for h in rows(s, "select id, label, approver_name, change_note, released_at, status from library_revision "
                             "where item_id = :i and released_at is not null order by id desc limit 200",
                          i=library_item_id)]
    return _map_main(r, hist)


@dataclass(frozen=True)
class Activity:
    change_request_id: UUID
    title: str
    reason: str
    author_name: str
    approver_name: Optional[str]
    covering_for: Optional[str]
    source: str
    items: int
    merged_at: datetime
    item_titles: list[str]


def activity(s: TenantSession, line_id: UUID, *, days: int = 7, now: Optional[datetime] = None) -> list[Activity]:
    """What changed in line main in the last ``days`` days and who approved it, newest first."""
    require_visible(s, "line", line_id)
    since = (now or datetime.now(timezone.utc)) - timedelta(days=max(1, min(days, 366)))
    return [Activity(change_request_id=r.id, title=r.title, reason=r.reason, author_name=r.author_name,
                     approver_name=r.approver_name, covering_for=r.covering_for, source=r.source,
                     items=int(r.n or 0), merged_at=r.merged_at, item_titles=list(r.titles or []))
            for r in rows(s, "select c.id, c.title, c.reason, c.author_name, c.approver_name, c.covering_for, c.source, "
                             "c.merged_at, (select count(*) from change_request_item i where i.change_request_id = c.id) "
                             "as n, (select array_agg(i.title order by i.position) from change_request_item i "
                             "where i.change_request_id = c.id) as titles from change_request c where c.line_id = :l "
                             "and c.status = 'merged' and c.merged_at >= :since order by c.merged_at desc limit :n",
                          l=line_id, since=since, n=MAX_ACTIVITY)]


# ---- search and answer sources ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SearchResult:
    main: list[MainItem]
    workspace: list[WorkItem]


def search(s: TenantSession, q: str, *, line_id: Optional[UUID] = None) -> SearchResult:
    """Line main for everyone (one line or all), and the caller's own workspace."""
    term = _text(q, "q", 100)
    params: dict[str, Any] = {"q": _like(term or ""), "n": MAX_SEARCH, "me": s.user_id}
    lw = ""
    if line_id is not None:
        require_visible(s, "line", line_id)
        lw = " and x.line_id = :l"
        params["l"] = line_id
    main = [_map_main(r) for r in rows(s, f"{_MAIN_SELECT} where (x.title ilike :q or r.body->>'text' ilike :q){lw} "
                                          "order by x.id limit :n", **params)]
    ww = " and line_id = :l" if line_id is not None else ""
    ws = [_map_wi(r) for r in rows(s, f"select {_WI_COLS} from workspace_item where owner_id = :me "
                                      f"and (title ilike :q or body ilike :q){ww} order by id limit :n", **params)]
    return SearchResult(main=main, workspace=ws)


@dataclass(frozen=True)
class AnswerSource:
    label: str                     # "line main" | "draft"
    title: str
    text: Optional[str]
    kind: str
    library_item_id: Optional[UUID] = None
    revision_label: Optional[str] = None
    workspace_item_id: Optional[UUID] = None


def answer_sources(s: TenantSession, line_id: UUID, *, q: Optional[str] = None, limit: int = 20) -> list[AnswerSource]:
    """What the troubleshoot AI and the Teams bot may answer from: line main first, then only the asker's own
    drafts, labelled "draft". Someone else's draft is never used, even when it is shared with the asker."""
    require_visible(s, "line", line_id)
    n = max(1, min(limit, MAX_SEARCH))
    term = q.strip() if q and q.strip() else None
    params: dict[str, Any] = {"l": line_id, "n": n, "me": s.user_id, "q": _like(term) if term else None}
    filt = " and (x.title ilike :q or r.body->>'text' ilike :q)" if term else ""
    main = [AnswerSource(label="line main", title=m.title, text=m.body, kind=m.kind, library_item_id=m.id,
                         revision_label=m.label)
            for m in (_map_main(r) for r in rows(s, f"{_MAIN_SELECT} where x.line_id = :l{filt} order by x.id "
                                                    "limit :n", **params))]
    wf = " and (title ilike :q or body ilike :q)" if term else ""
    drafts = [AnswerSource(label="draft", title=w.title, text=w.body, kind=w.kind, workspace_item_id=w.id)
              for w in (_map_wi(r) for r in rows(s, f"select {_WI_COLS} from workspace_item where owner_id = :me "
                                                    f"and line_id = :l and status <> 'published'{wf} order by id "
                                                    "limit :n", **params))]
    return (main + drafts)[: n * 2]


# ---- handover -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Owned:
    kind: str                      # workspace_item | workspace_project | change_request | stewardship
    id: UUID
    title: str
    line_id: Optional[UUID]
    detail: Optional[str]


@dataclass(frozen=True)
class Handover:
    id: UUID
    from_user: UUID
    to_user: Optional[UUID]
    to_name: Optional[str]
    line_id: Optional[UUID]
    skipped: bool
    reason: Optional[str]
    items_moved: dict[str, Any]
    by_user: Optional[UUID]
    at: datetime


_HO_COLS = "id, from_user, to_user, to_name, line_id, skipped, reason, items_moved, by_user, at"


def _map_ho(r: Any) -> Handover:
    return Handover(id=r.id, from_user=r.from_user, to_user=r.to_user, to_name=r.to_name, line_id=r.line_id,
                    skipped=r.skipped, reason=r.reason, items_moved=_jsonv(r.items_moved, {}), by_user=r.by_user,
                    at=r.at)


def owned_by(s: TenantSession, user_id: UUID) -> list[Owned]:
    """Everything a person owns on the company's lines (drafts by title only). Owners and admins only."""
    _require_admin(s)
    return [Owned(kind=r.kind, id=r.id, title=r.title, line_id=r.line_id, detail=r.detail)
            for r in rows(s, "select kind, id, title, line_id, detail from line_hub_owned(:t, :u) order by kind, id",
                          t=s.tenant_id, u=user_id)]


def handover(s: TenantSession, from_user: UUID, to_user: UUID, *, to_name: str,
             line_id: Optional[UUID] = None) -> Handover:
    """Move a person's drafts, projects, open change requests and stewardships to another member. Nothing is
    deleted; a handover record is kept."""
    _require_admin(s)
    if from_user == to_user:
        raise _bad("to_user", "hand over to someone else")
    if not _is_member(s, to_user):
        raise _bad("to_user", "the new owner must be a member of this company", user_id=str(to_user))
    if line_id is not None:
        require_visible(s, "line", line_id)
    name = _text(to_name, "to_name", 120)
    r = one_or_none(s, "select line_hub_move(:t, :f, :to, :l, :n) as moved", t=s.tenant_id, f=from_user, to=to_user,
                    l=line_id, n=name)
    moved = _jsonv(r.moved, {}) if r else {}
    hid = uuid7()
    execute(s, "insert into handover (id, tenant_id, from_user, to_user, to_name, line_id, items_moved, by_user) "
               "values (:id, :t, :f, :to, :n, :l, cast(:m as jsonb), :u)",
            id=hid, t=s.tenant_id, f=from_user, to=to_user, n=name, l=line_id, m=json.dumps(moved), u=s.user_id)
    return _get_handover(s, hid)


def skip_handover(s: TenantSession, from_user: UUID, *, reason: str) -> Handover:
    """An admin records that this person's line work is not handed over (with a reason): removal is then allowed."""
    _require_admin(s)
    why = _text(reason, "reason", 2000)
    hid = uuid7()
    execute(s, "insert into handover (id, tenant_id, from_user, skipped, reason, by_user) values "
               "(:id, :t, :f, true, :r, :u)", id=hid, t=s.tenant_id, f=from_user, r=why, u=s.user_id)
    return _get_handover(s, hid)


def _get_handover(s: TenantSession, hid: UUID) -> Handover:
    r = one_or_none(s, f"select {_HO_COLS} from handover where id = :id", id=hid)
    if r is None:
        raise StoreNotFound(f"handover {hid} not found", details={"table": "handover"})
    return _map_ho(r)


def list_handovers(s: TenantSession, *, from_user: Optional[UUID] = None) -> list[Handover]:
    sql = f"select {_HO_COLS} from handover"
    if from_user is not None:
        sql += " where from_user = :f"
    return [_map_ho(r) for r in rows(s, sql + " order by id desc limit 200", f=from_user)]


def handover_pending(s: TenantSession, user_id: UUID) -> bool:
    """Whether removing this member would be blocked (they still own line work and no skip was recorded)."""
    _require_admin(s)
    if one_or_none(s, "select 1 from handover where from_user = :u and skipped and line_id is null", u=user_id):
        return False
    drafts = ("workspace_item", "workspace_project")
    return any(o.kind not in drafts or o.line_id is not None for o in owned_by(s, user_id))


# ---- one-time move of existing content -------------------------------------------------------------------

@dataclass(frozen=True)
class MoveResult:
    created: int
    skipped: int
    item_ids: list[UUID]


def adopt_suggestions(s: TenantSession, line_id: UUID) -> MoveResult:
    """Move the line's proposed machine-knowledge suggestions into the caller's workspace as private drafts (once
    each, by suggestion id), so they are published to line main through review like everything else."""
    require_visible(s, "line", line_id)
    created: list[UUID] = []
    skipped = 0
    for r in rows(s, "select k.id, k.machine_id, k.section, k.text, m.name as machine_name from knowledge_suggestion k "
                     "join machine m on m.id = k.machine_id where m.line_id = :l and k.status = 'proposed' "
                     "order by k.id limit :n", l=line_id, n=MAX_NOTES):
        got = one_or_none(s, "insert into workspace_item (id, tenant_id, owner_id, line_id, machine_id, kind, title, "
                             "body, tags, source, source_key) values (:id, :t, :u, :l, :m, 'machine_knowledge', :title, "
                             ":b, :tags, 'knowledge_suggestion', :sk) on conflict (tenant_id, source, source_key) "
                             "where source_key is not null do nothing returning id",
                          id=uuid7(), t=s.tenant_id, u=s.user_id, l=line_id, m=r.machine_id,
                          title=f"{r.machine_name}: {r.section.replace('_', ' ')}"[:300], b=r.text,
                          tags=[r.section.replace("_", "-")], sk=f"suggestion:{r.id}")
        if got is None:
            skipped += 1
        else:
            created.append(got.id)
    return MoveResult(created=len(created), skipped=skipped, item_ids=created)


@dataclass(frozen=True)
class PersonalNoteIn:
    key: str                       # the note's id where it lived before (phone, browser), for idempotence
    title: str
    body: str
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None


def import_personal_notes(s: TenantSession, notes: Sequence[PersonalNoteIn]) -> MoveResult:
    """Move personal notes into the caller's workspace as private notes (once each, by key)."""
    if len(notes) > MAX_NOTES:
        raise _bad("notes", f"at most {MAX_NOTES} notes at once")
    created: list[UUID] = []
    skipped = 0
    for n in notes:
        key = _text(n.key, "key", 150)
        title = _text(n.title, "title", 300)
        body = _body(n.body)
        if body is None:
            raise _bad("body", "a note needs text")
        line_id = _place(s, n.line_id, n.machine_id)
        got = one_or_none(s, "insert into workspace_item (id, tenant_id, owner_id, line_id, machine_id, kind, title, "
                             "body, source, source_key) values (:id, :t, :u, :l, :m, 'note', :title, :b, "
                             "'personal_note', :sk) on conflict (tenant_id, source, source_key) "
                             "where source_key is not null do nothing returning id",
                          id=uuid7(), t=s.tenant_id, u=s.user_id, l=line_id, m=n.machine_id, title=title, b=body,
                          sk=f"{s.user_id}:{key}")
        if got is None:
            skipped += 1
        else:
            created.append(got.id)
    return MoveResult(created=len(created), skipped=skipped, item_ids=created)
