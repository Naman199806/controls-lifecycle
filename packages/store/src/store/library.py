"""Engineering library and machine knowledge repository (brief 106).

* Library items of a line or a machine with revisions: a file (bytes in object storage, referenced by ``file_ref``)
  or a structured body. Revisions are labelled A, B, C ... or 1.0, 1.1 ...; a later revision needs a change note.
  Releasing needs a named approver and supersedes the previously released revision; a new draft supersedes an
  older unreleased draft. The item's ``current_revision_id`` is the released revision.
* FMEA documents (PFMEA / DFMEA / equipment FMEA) with rows; revisions like documents (``family_id``). This module
  stores the ratings, RPN and AP the caller computed with ``rules.fmea``; it never judges a row.
* DOE studies: factors, responses, design, results and analysis as JSON (``rules.doe`` computes them).
* Machine knowledge: markdown sections, one row per saved version (optimistic: a save names the version it
  edited); restore writes a new version. AI suggestions wait for a person to accept (as is or edited) or reject.
* ``knowledge_sources``: resolved incidents, approved 8D root causes and work orders of a machine (read only).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

KINDS = ("maintenance", "design", "fixture", "drawing", "fmea", "doe", "procedure", "other")
REV_SCHEMES = ("letter", "number")
REV_STATUSES = ("draft", "released", "superseded")
SECTIONS = ("overview", "known_issues", "settings", "tips", "contacts")
FMEA_TYPES = ("pfmea", "dfmea", "efmea")
DOE_STATUSES = ("designed", "running", "analysed")
SUGGESTION_STATUSES = ("proposed", "accepted", "rejected")
MAX_TAGS = 20
MAX_EXPORT_ITEMS = 2000
MAX_MACHINE_ITEMS = 500
MAX_HISTORY = 200
MAX_FMEA_ROWS = 2000
MAX_SOURCES = 50
MAX_BODY = 50000


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _text(v: Optional[str], name: str, limit: int, *, required: bool = True) -> Optional[str]:
    t = " ".join((v or "").split())
    if not t:
        if required:
            raise _bad(name, f"{name.replace('_', ' ')} is required")
        return None
    if len(t) > limit:
        raise _bad(name, f"{name.replace('_', ' ')} must be at most {limit} characters")
    return t


def _tags(v: Sequence[str]) -> list[str]:
    out: list[str] = []
    for t in v or ():
        t = " ".join(str(t).split()).lower()[:40]
        if t and t not in out:
            out.append(t)
    if len(out) > MAX_TAGS:
        raise _bad("tags", f"at most {MAX_TAGS} tags")
    return out


def _machine_line(s: TenantSession, machine_id: UUID) -> UUID:
    r = one_or_none(s, "select line_id from machine where id = :id", id=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return r.line_id


def _machine_on_line(s: TenantSession, machine_id: Optional[UUID], line_id: UUID) -> None:
    if machine_id is not None and _machine_line(s, machine_id) != line_id:
        raise _bad("machine_id", "the machine is not on this line", line_id=str(line_id))


# ---- items ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ItemIn:
    line_id: UUID
    kind: str
    title: str
    machine_id: Optional[UUID] = None
    tags: Sequence[str] = ()
    description: Optional[str] = None
    rev_scheme: str = "letter"
    cad_part_id: Optional[UUID] = None


@dataclass(frozen=True)
class Item:
    id: UUID
    scope: str
    scope_id: UUID
    line_id: UUID
    line_name: Optional[str]
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    kind: str
    title: str
    description: Optional[str]
    tags: list[str]
    rev_scheme: str
    cad_part_id: Optional[UUID]
    current_revision_id: Optional[UUID]
    current_label: Optional[str]
    latest_revision_id: Optional[UUID]
    latest_label: Optional[str]
    latest_status: Optional[str]
    revision_count: int
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


_ITEM_SELECT = """
select x.id, x.scope, x.scope_id, x.line_id, l.name as line_name, x.machine_id, m.name as machine_name, x.kind,
       x.title, x.description, x.tags, x.rev_scheme, x.cad_part_id, x.current_revision_id,
       cr.label as current_label, lr.id as latest_revision_id, lr.label as latest_label, lr.status as latest_status,
       (select count(*) from library_revision c where c.item_id = x.id) as revision_count,
       x.created_by, x.created_at, x.updated_at
from library_item x
left join line l on l.id = x.line_id
left join machine m on m.id = x.machine_id
left join library_revision cr on cr.id = x.current_revision_id
left join lateral (select r.id, r.label, r.status from library_revision r where r.item_id = x.id
                   order by r.id desc limit 1) lr on true
"""


def _map_item(r: Any) -> Item:
    return Item(id=r.id, scope=r.scope, scope_id=r.scope_id, line_id=r.line_id, line_name=r.line_name,
                machine_id=r.machine_id, machine_name=r.machine_name, kind=r.kind, title=r.title,
                description=r.description, tags=list(r.tags or []), rev_scheme=r.rev_scheme, cad_part_id=r.cad_part_id,
                current_revision_id=r.current_revision_id, current_label=r.current_label,
                latest_revision_id=r.latest_revision_id, latest_label=r.latest_label, latest_status=r.latest_status,
                revision_count=int(r.revision_count or 0), created_by=r.created_by, created_at=r.created_at,
                updated_at=r.updated_at)


def create_item(s: TenantSession, p: ItemIn) -> Item:
    if p.kind not in KINDS:
        raise _bad("kind", "unknown kind", allowed=list(KINDS))
    if p.rev_scheme not in REV_SCHEMES:
        raise _bad("rev_scheme", "revision scheme must be letter or number")
    title = _text(p.title, "title", 300)
    desc = _text(p.description, "description", 2000, required=False)
    require_visible(s, "line", p.line_id)
    _machine_on_line(s, p.machine_id, p.line_id)
    scope, scope_id = ("machine", p.machine_id) if p.machine_id else ("line", p.line_id)
    iid = uuid7()
    execute(s, "insert into library_item (id, tenant_id, scope, scope_id, line_id, machine_id, kind, title, "
               "description, tags, rev_scheme, cad_part_id, created_by) values (:id, :t, :sc, :sid, :l, :m, :k, "
               ":title, :d, :tags, :rs, :cad, :u)",
            id=iid, t=s.tenant_id, sc=scope, sid=scope_id, l=p.line_id, m=p.machine_id, k=p.kind, title=title,
            d=desc, tags=_tags(p.tags), rs=p.rev_scheme, cad=p.cad_part_id, u=s.user_id)
    return get_item(s, iid)


def get_item(s: TenantSession, item_id: UUID) -> Item:
    r = one_or_none(s, f"{_ITEM_SELECT} where x.id = :id", id=item_id)
    if r is None:
        raise StoreNotFound(f"library item {item_id} not found", details={"table": "library_item", "id": str(item_id)})
    return _map_item(r)


_UNSET: Any = object()


def update_item(s: TenantSession, item_id: UUID, *, title: Optional[str] = None, kind: Optional[str] = None,
                tags: Optional[Sequence[str]] = None, description: Any = _UNSET, machine_id: Any = _UNSET) -> Item:
    cur = get_item(s, item_id)
    if kind is not None and kind not in KINDS:
        raise _bad("kind", "unknown kind", allowed=list(KINDS))
    mid = cur.machine_id if machine_id is _UNSET else machine_id
    if machine_id is not _UNSET:
        _machine_on_line(s, mid, cur.line_id)
    scope, scope_id = ("machine", mid) if mid else ("line", cur.line_id)
    execute(s, "update library_item set title = :title, kind = :k, tags = :tags, description = :d, machine_id = :m, "
               "scope = :sc, scope_id = :sid, updated_at = now() where id = :id",
            id=item_id, title=_text(title, "title", 300) if title is not None else cur.title, k=kind or cur.kind,
            tags=_tags(tags) if tags is not None else cur.tags,
            d=cur.description if description is _UNSET else _text(description, "description", 2000, required=False),
            m=mid, sc=scope, sid=scope_id)
    return get_item(s, item_id)


def list_items(s: TenantSession, line_id: UUID, *, kind: Optional[str | Sequence[str]] = None,
               machine_id: Optional[UUID] = None, q: Optional[str] = None, tag: Optional[str] = None,
               cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Item]:
    where = ["line_id = :line"]
    params: dict[str, Any] = {"line": line_id}
    if kind:
        kinds = [kind] if isinstance(kind, str) else list(kind)
        where.append("kind = any(:kinds)")
        params["kinds"] = kinds
    if machine_id is not None:
        where.append("machine_id = :m")
        params["m"] = machine_id
    if q and q.strip():
        where.append("(title ilike :q or array_to_string(tags, ' ') ilike :q)")
        params["q"] = "%" + re.sub(r"([%_\\])", r"\\\1", q.strip()[:100]) + "%"
    if tag and tag.strip():
        where.append(":tag = any(tags)")
        params["tag"] = " ".join(tag.split()).lower()
    page = paged_by_id(s, "library_item", "select id from library_item", where, params, cursor, limit, lambda r: r.id)
    items = [get_item(s, i) for i in page.items]
    return Page(items=items, next_cursor=page.next_cursor)


def list_for_machine(s: TenantSession, machine_id: UUID) -> list[Item]:
    return [_map_item(r) for r in rows(s, f"{_ITEM_SELECT} where x.machine_id = :m order by x.id limit :n",
                                       m=machine_id, n=MAX_MACHINE_ITEMS)]


def find_by_cad_part(s: TenantSession, cad_part_id: UUID) -> Optional[Item]:
    r = one_or_none(s, f"{_ITEM_SELECT} where x.cad_part_id = :c order by x.id limit 1", c=cad_part_id)
    return _map_item(r) if r else None


# ---- revisions ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class RevisionIn:
    file_ref: Optional[str] = None
    filename: Optional[str] = None
    media_type: Optional[str] = None
    size_bytes: Optional[int] = None
    sha256: Optional[str] = None
    body: Optional[dict[str, Any]] = None
    change_note: Optional[str] = None
    label: Optional[str] = None


@dataclass(frozen=True)
class Revision:
    id: UUID
    item_id: UUID
    label: str
    file_ref: Optional[str]
    filename: Optional[str]
    media_type: Optional[str]
    size_bytes: Optional[int]
    sha256: Optional[str]
    body: Optional[dict[str, Any]]
    change_note: Optional[str]
    status: str
    approver_name: Optional[str]
    released_by: Optional[UUID]
    released_at: Optional[datetime]
    superseded_at: Optional[datetime]
    created_by: Optional[UUID]
    created_at: datetime


_REV_COLS = ("id, item_id, label, file_ref, filename, media_type, size_bytes, sha256, body, change_note, status, "
             "approver_name, released_by, released_at, superseded_at, created_by, created_at")


def _map_rev(r: Any) -> Revision:
    return Revision(id=r.id, item_id=r.item_id, label=r.label, file_ref=r.file_ref, filename=r.filename,
                    media_type=r.media_type, size_bytes=r.size_bytes, sha256=r.sha256,
                    body=_json(r.body, None) if r.body is not None else None, change_note=r.change_note,
                    status=r.status, approver_name=r.approver_name, released_by=r.released_by,
                    released_at=r.released_at, superseded_at=r.superseded_at, created_by=r.created_by,
                    created_at=r.created_at)


def _letter_next(label: str) -> str:
    if not re.fullmatch(r"[A-Z]+", label):
        return "A"
    n = 0
    for ch in label:
        n = n * 26 + (ord(ch) - 64)
    n += 1
    out = ""
    while n:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def next_label(scheme: str, last: Optional[str]) -> str:
    if scheme == "number":
        m = re.fullmatch(r"(\d+)\.(\d+)", last or "")
        return f"{m.group(1)}.{int(m.group(2)) + 1}" if m else "1.0"
    return _letter_next(last) if last else "A"


def add_revision(s: TenantSession, item_id: UUID, r: RevisionIn) -> Revision:
    """A new draft revision. Supersedes an older unreleased draft; the released revision stays until a release."""
    it = get_item(s, item_id)
    if not r.file_ref and r.body is None:
        raise _bad("file", "a revision needs a file or a body")
    if r.sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", r.sha256):
        raise _bad("sha256", "sha256 must be 64 lowercase hex characters")
    note = _text(r.change_note, "change_note", 2000, required=it.revision_count > 0)
    last = one_or_none(s, "select label from library_revision where item_id = :i order by id desc limit 1", i=item_id)
    label = _text(r.label, "label", 20, required=False) or next_label(it.rev_scheme, last.label if last else None)
    if one_or_none(s, "select 1 from library_revision where item_id = :i and label = :l", i=item_id, l=label):
        raise _bad("label", f"revision {label} already exists")
    execute(s, "update library_revision set status = 'superseded', superseded_at = now() "
               "where item_id = :i and status = 'draft'", i=item_id)
    rid = uuid7()
    execute(s, "insert into library_revision (id, tenant_id, item_id, label, file_ref, filename, media_type, "
               "size_bytes, sha256, body, change_note, created_by) values (:id, :t, :i, :l, :f, :fn, :mt, :sz, :sha, "
               "cast(:body as jsonb), :note, :u)",
            id=rid, t=s.tenant_id, i=item_id, l=label, f=r.file_ref, fn=(r.filename or None) and r.filename[:255],
            mt=(r.media_type or None) and r.media_type[:120], sz=r.size_bytes, sha=r.sha256,
            body=None if r.body is None else json.dumps(r.body, default=str), note=note, u=s.user_id)
    execute(s, "update library_item set updated_at = now() where id = :i", i=item_id)
    return get_revision(s, rid)


def get_revision(s: TenantSession, revision_id: UUID) -> Revision:
    r = one_or_none(s, f"select {_REV_COLS} from library_revision where id = :id", id=revision_id)
    if r is None:
        raise StoreNotFound(f"revision {revision_id} not found",
                            details={"table": "library_revision", "id": str(revision_id)})
    return _map_rev(r)


def list_revisions(s: TenantSession, item_id: UUID) -> list[Revision]:
    get_item(s, item_id)
    return [_map_rev(r) for r in rows(s, f"select {_REV_COLS} from library_revision where item_id = :i order by id "
                                         "limit :n", i=item_id, n=MAX_HISTORY)]


def release_revision(s: TenantSession, revision_id: UUID, *, approver_name: str) -> Revision:
    """Release a draft with a named approver; the previously released revision becomes superseded."""
    cur = get_revision(s, revision_id)
    name = _text(approver_name, "approver_name", 120)
    if cur.status != "draft":
        raise StoreInvalidTransition(f"revision {cur.label} is {cur.status}; only a draft can be released",
                                     details={"status": cur.status, "allowed": ["draft"]})
    execute(s, "update library_revision set status = 'superseded', superseded_at = now() "
               "where item_id = :i and status = 'released'", i=cur.item_id)
    execute(s, "update library_revision set status = 'released', approver_name = :n, released_by = :u, "
               "released_at = now() where id = :id", id=revision_id, n=name, u=s.user_id)
    execute(s, "update library_item set current_revision_id = :r, updated_at = now() where id = :i",
            r=revision_id, i=cur.item_id)
    return get_revision(s, revision_id)


def line_export(s: TenantSession, line_id: UUID) -> list[tuple[Item, list[Revision]]]:
    """Every item of the line (bounded) with all its revisions, oldest first: the zip export and its index."""
    require_visible(s, "line", line_id)
    items = [_map_item(r) for r in rows(s, f"{_ITEM_SELECT} where x.line_id = :l order by x.id limit :n",
                                        l=line_id, n=MAX_EXPORT_ITEMS)]
    by: dict[UUID, list[Revision]] = {i.id: [] for i in items}
    if items:
        for r in rows(s, f"select {_REV_COLS} from library_revision where item_id = any(:ids) order by id",
                      ids=list(by)):
            by[r.item_id].append(_map_rev(r))
    return [(i, by[i.id]) for i in items]


# ---- machine knowledge ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Note:
    machine_id: UUID
    section: str
    body: str
    version: int
    note: Optional[str]
    restored_from: Optional[int]
    suggestion_id: Optional[UUID]
    edited_by: Optional[UUID]
    edited_at: Optional[datetime]


_NOTE_COLS = "machine_id, section, body, version, note, restored_from, suggestion_id, edited_by, edited_at"


def _map_note(r: Any) -> Note:
    return Note(machine_id=r.machine_id, section=r.section, body=r.body, version=r.version, note=r.note,
                restored_from=r.restored_from, suggestion_id=r.suggestion_id, edited_by=r.edited_by,
                edited_at=r.edited_at)


def _section(v: str) -> str:
    if v not in SECTIONS:
        raise _bad("section", "unknown section", allowed=list(SECTIONS))
    return v


def _current(s: TenantSession, machine_id: UUID, section: str) -> Optional[Note]:
    r = one_or_none(s, f"select {_NOTE_COLS} from machine_note where machine_id = :m and section = :s "
                       "order by version desc limit 1", m=machine_id, s=section)
    return _map_note(r) if r else None


def knowledge(s: TenantSession, machine_id: UUID) -> list[Note]:
    """The current version of every section (version 0 and an empty body when never written)."""
    require_visible(s, "machine", machine_id)
    got = {r.section: _map_note(r) for r in rows(
        s, f"select distinct on (section) {_NOTE_COLS} from machine_note where machine_id = :m "
           "order by section, version desc", m=machine_id)}
    return [got.get(sec) or Note(machine_id, sec, "", 0, None, None, None, None, None) for sec in SECTIONS]


def save_section(s: TenantSession, machine_id: UUID, section: str, body: str, *, base_version: int,
                 note: Optional[str] = None, suggestion_id: Optional[UUID] = None,
                 restored_from: Optional[int] = None) -> Note:
    """A new version of a section. ``base_version`` is the version the person edited: a newer save is a conflict."""
    _section(section)
    require_visible(s, "machine", machine_id)
    if len(body or "") > MAX_BODY:
        raise _bad("body", f"a section is at most {MAX_BODY} characters")
    cur = _current(s, machine_id, section)
    have = cur.version if cur else 0
    if base_version != have:
        raise StoreInvalidTransition("someone saved this section since you opened it; reload and edit again",
                                     details={"current_version": have, "base_version": base_version})
    execute(s, "insert into machine_note (id, tenant_id, machine_id, section, body, version, note, restored_from, "
               "suggestion_id, edited_by) values (:id, :t, :m, :s, :b, :v, :n, :rf, :sg, :u)",
            id=uuid7(), t=s.tenant_id, m=machine_id, s=section, b=(body or "").strip("\n"), v=have + 1,
            n=_text(note, "note", 500, required=False), rf=restored_from, sg=suggestion_id, u=s.user_id)
    got = _current(s, machine_id, section)
    assert got is not None
    return got


def section_history(s: TenantSession, machine_id: UUID, section: str) -> list[Note]:
    _section(section)
    require_visible(s, "machine", machine_id)
    return [_map_note(r) for r in rows(s, f"select {_NOTE_COLS} from machine_note where machine_id = :m and "
                                          "section = :s order by version desc limit :n",
                                       m=machine_id, s=section, n=MAX_HISTORY)]


def restore_section(s: TenantSession, machine_id: UUID, section: str, version: int) -> Note:
    _section(section)
    r = one_or_none(s, f"select {_NOTE_COLS} from machine_note where machine_id = :m and section = :s and "
                       "version = :v", m=machine_id, s=section, v=version)
    if r is None:
        raise StoreNotFound(f"version {version} of {section} not found", details={"table": "machine_note"})
    cur = _current(s, machine_id, section)
    return save_section(s, machine_id, section, r.body, base_version=cur.version if cur else 0,
                        note=f"Restored version {version}", restored_from=version)


# ---- AI suggestions --------------------------------------------------------------------------------

@dataclass(frozen=True)
class SuggestionIn:
    machine_id: UUID
    section: str
    text: str
    cites: list[dict[str, Any]]
    source_key: str
    model: Optional[str] = None


@dataclass(frozen=True)
class Suggestion:
    id: UUID
    machine_id: UUID
    section: str
    text: str
    cites: list[dict[str, Any]]
    status: str
    accepted_text: Optional[str]
    model: Optional[str]
    source_key: str
    decided_by: Optional[UUID]
    decided_at: Optional[datetime]
    created_at: datetime


_SUG_COLS = ("id, machine_id, section, text, cites, status, accepted_text, model, source_key, decided_by, "
             "decided_at, created_at")


def _map_sug(r: Any) -> Suggestion:
    return Suggestion(id=r.id, machine_id=r.machine_id, section=r.section, text=r.text, cites=_json(r.cites, []),
                      status=r.status, accepted_text=r.accepted_text, model=r.model, source_key=r.source_key,
                      decided_by=r.decided_by, decided_at=r.decided_at, created_at=r.created_at)


def add_suggestions(s: TenantSession, items: Sequence[SuggestionIn]) -> list[Suggestion]:
    """Store proposed suggestions; one already made from the same source is skipped (returned list omits it)."""
    out: list[Suggestion] = []
    for p in items:
        _section(p.section)
        require_visible(s, "machine", p.machine_id)
        r = one_or_none(s, f"insert into knowledge_suggestion (id, tenant_id, machine_id, section, text, cites, model, "
                           "source_key) values (:id, :t, :m, :s, :x, cast(:c as jsonb), :model, :k) "
                           f"on conflict (tenant_id, machine_id, source_key) do nothing returning {_SUG_COLS}",
                        id=uuid7(), t=s.tenant_id, m=p.machine_id, s=p.section, x=_text(p.text, "text", 2000),
                        c=json.dumps(p.cites, default=str), model=(p.model or None) and p.model[:200],
                        k=p.source_key[:200])
        if r is not None:
            out.append(_map_sug(r))
    return out


def known_source_keys(s: TenantSession, machine_id: UUID) -> set[str]:
    return {r.source_key for r in rows(s, "select source_key from knowledge_suggestion where machine_id = :m",
                                       m=machine_id)}


def list_suggestions(s: TenantSession, machine_id: UUID, *, status: Optional[str] = "proposed") -> list[Suggestion]:
    sql = f"select {_SUG_COLS} from knowledge_suggestion where machine_id = :m"
    if status:
        sql += " and status = :st"
    return [_map_sug(r) for r in rows(s, sql + " order by id limit :n", m=machine_id, st=status, n=MAX_HISTORY)]


def get_suggestion(s: TenantSession, suggestion_id: UUID) -> Suggestion:
    r = one_or_none(s, f"select {_SUG_COLS} from knowledge_suggestion where id = :id", id=suggestion_id)
    if r is None:
        raise StoreNotFound(f"suggestion {suggestion_id} not found", details={"table": "knowledge_suggestion"})
    return _map_sug(r)


def decide_suggestion(s: TenantSession, suggestion_id: UUID, decision: str,
                      text: Optional[str] = None) -> tuple[Suggestion, Optional[Note]]:
    """A person accepts (optionally edited: appended to the section as a new version) or rejects a suggestion."""
    cur = get_suggestion(s, suggestion_id)
    if decision not in ("accept", "reject"):
        raise _bad("decision", "decision must be accept or reject")
    if cur.status != "proposed":
        raise StoreInvalidTransition(f"this suggestion was already {cur.status}", details={"status": cur.status})
    note: Optional[Note] = None
    kept = None
    if decision == "accept":
        kept = _text(text if text is not None else cur.text, "text", 2000)
        sec = _current(s, cur.machine_id, cur.section)
        body = (sec.body.rstrip() + "\n" if sec and sec.body.strip() else "") + f"- {kept}"
        note = save_section(s, cur.machine_id, cur.section, body, base_version=sec.version if sec else 0,
                            note="Accepted AI suggestion" + (" (edited)" if kept != cur.text else ""),
                            suggestion_id=cur.id)
    execute(s, "update knowledge_suggestion set status = :st, accepted_text = :k, decided_by = :u, decided_at = now() "
               "where id = :id", id=suggestion_id, st="accepted" if decision == "accept" else "rejected", k=kept,
            u=s.user_id)
    return get_suggestion(s, suggestion_id), note


@dataclass(frozen=True)
class KnowledgeSource:
    kind: str                     # incident | report | work_order
    id: str
    title: str
    text: str
    at: Optional[datetime]


def knowledge_sources(s: TenantSession, machine_id: UUID, *, since: datetime) -> list[KnowledgeSource]:
    """What was learned on this machine since ``since``: resolved incidents with their fix, approved 8D / 3D root
    causes with permanent fixes, and work orders. Incidents first, then reports, then work orders."""
    require_visible(s, "machine", machine_id)
    out: list[KnowledgeSource] = []
    for r in rows(s, "select id, title, fix_text, fault_code, resolved_at from incident where machine_id = :m and "
                     "status in ('resolved', 'closed') and fix_text is not null and resolved_at >= :since "
                     "order by resolved_at desc limit :n", m=machine_id, since=since, n=MAX_SOURCES):
        code = f" (fault {r.fault_code})" if r.fault_code else ""
        out.append(KnowledgeSource("incident", str(r.id), r.title + code, f"Fixed by: {r.fix_text}", r.resolved_at))
    for r in rows(s, "select id, kind, title, root_cause, permanent_fixes, approved_at from problem_report where "
                     "machine_id = :m and status = 'approved' and root_cause is not null and approved_at >= :since "
                     "order by approved_at desc limit :n", m=machine_id, since=since, n=MAX_SOURCES):
        fixes = "; ".join(str(f) for f in _json(r.permanent_fixes, []))
        out.append(KnowledgeSource("report", str(r.id), f"{r.kind.upper()}: {r.title}",
                                   f"Root cause: {r.root_cause}" + (f". Permanent fixes: {fixes}" if fixes else ""),
                                   r.approved_at))
    for r in rows(s, "select id, description, coalesce(closed_at, opened_at, opened_on::timestamptz) as at "
                     "from work_order where machine_id = :m and description is not null and "
                     "coalesce(closed_at, opened_at, opened_on::timestamptz) >= :since "
                     "order by 3 desc nulls last limit :n", m=machine_id, since=since, n=MAX_SOURCES):
        out.append(KnowledgeSource("work_order", str(r.id), "Work order", r.description, r.at))
    return out


# ---- FMEA -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class FmeaIn:
    line_id: UUID
    type: str
    title: str
    machine_id: Optional[UUID] = None
    revision: str = "A"


@dataclass(frozen=True)
class FmeaRowIn:
    data: dict[str, Any]
    severity: Optional[int] = None
    occurrence: Optional[int] = None
    detection: Optional[int] = None
    rpn: Optional[int] = None
    ap: Optional[str] = None
    source_pfmea_item_id: Optional[UUID] = None


@dataclass(frozen=True)
class FmeaRowRec:
    id: UUID
    position: int
    data: dict[str, Any]
    severity: Optional[int]
    occurrence: Optional[int]
    detection: Optional[int]
    rpn: Optional[int]
    ap: Optional[str]
    source_pfmea_item_id: Optional[UUID]


@dataclass(frozen=True)
class Fmea:
    id: UUID
    family_id: UUID
    line_id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    type: str
    title: str
    revision: str
    status: str
    change_note: Optional[str]
    approver_name: Optional[str]
    released_by: Optional[UUID]
    released_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    row_count: int
    rows: list[FmeaRowRec] = field(default_factory=list)


_FMEA_SELECT = ("select f.id, f.family_id, f.line_id, f.machine_id, m.name as machine_name, f.type, f.title, "
                "f.revision, f.status, f.change_note, f.approver_name, f.released_by, f.released_at, f.created_at, "
                "f.updated_at, (select count(*) from fmea_row r where r.fmea_id = f.id) as row_count "
                "from fmea f left join machine m on m.id = f.machine_id")


def _map_fmea(r: Any, rows_: Optional[list[FmeaRowRec]] = None) -> Fmea:
    return Fmea(id=r.id, family_id=r.family_id, line_id=r.line_id, machine_id=r.machine_id,
                machine_name=r.machine_name, type=r.type, title=r.title, revision=r.revision, status=r.status,
                change_note=r.change_note, approver_name=r.approver_name, released_by=r.released_by,
                released_at=r.released_at, created_at=r.created_at, updated_at=r.updated_at,
                row_count=int(r.row_count or 0), rows=rows_ or [])


def _insert_rows(s: TenantSession, fmea_id: UUID, items: Sequence[FmeaRowIn]) -> None:
    if len(items) > MAX_FMEA_ROWS:
        raise _bad("rows", f"at most {MAX_FMEA_ROWS} rows")
    for pos, x in enumerate(items):
        execute(s, "insert into fmea_row (id, tenant_id, fmea_id, position, data, severity, occurrence, detection, "
                   "rpn, ap, source_pfmea_item_id) values (:id, :t, :f, :p, cast(:d as jsonb), :s, :o, :de, :rpn, "
                   ":ap, :src)",
                id=uuid7(), t=s.tenant_id, f=fmea_id, p=pos, d=json.dumps(x.data, default=str), s=x.severity,
                o=x.occurrence, de=x.detection, rpn=x.rpn, ap=x.ap, src=x.source_pfmea_item_id)


def create_fmea(s: TenantSession, p: FmeaIn, items: Sequence[FmeaRowIn] = ()) -> Fmea:
    if p.type not in FMEA_TYPES:
        raise _bad("type", "type must be pfmea, dfmea or efmea", allowed=list(FMEA_TYPES))
    title = _text(p.title, "title", 300)
    require_visible(s, "line", p.line_id)
    _machine_on_line(s, p.machine_id, p.line_id)
    fid = uuid7()
    execute(s, "insert into fmea (id, tenant_id, family_id, line_id, machine_id, type, title, revision, created_by) "
               "values (:id, :t, :id, :l, :m, :ty, :title, :rev, :u)",
            id=fid, t=s.tenant_id, l=p.line_id, m=p.machine_id, ty=p.type, title=title,
            rev=_text(p.revision, "revision", 20), u=s.user_id)
    _insert_rows(s, fid, items)
    return get_fmea(s, fid)


def get_fmea(s: TenantSession, fmea_id: UUID) -> Fmea:
    r = one_or_none(s, f"{_FMEA_SELECT} where f.id = :id", id=fmea_id)
    if r is None:
        raise StoreNotFound(f"FMEA {fmea_id} not found", details={"table": "fmea", "id": str(fmea_id)})
    recs = [FmeaRowRec(id=x.id, position=x.position, data=_json(x.data, {}), severity=x.severity,
                       occurrence=x.occurrence, detection=x.detection, rpn=x.rpn, ap=x.ap,
                       source_pfmea_item_id=x.source_pfmea_item_id)
            for x in rows(s, "select id, position, data, severity, occurrence, detection, rpn, ap, "
                             "source_pfmea_item_id from fmea_row where fmea_id = :f order by position", f=fmea_id)]
    return _map_fmea(r, recs)


def list_fmeas(s: TenantSession, line_id: UUID, *, type: Optional[str] = None,  # noqa: A002
               cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Fmea]:
    where = ["line_id = :l"]
    params: dict[str, Any] = {"l": line_id}
    if type:
        where.append("type = :ty")
        params["ty"] = type
    page = paged_by_id(s, "fmea", "select id from fmea", where, params, cursor, limit, lambda r: r.id)
    out = [_map_fmea(one_or_none(s, f"{_FMEA_SELECT} where f.id = :id", id=i)) for i in page.items]
    return Page(items=out, next_cursor=page.next_cursor)


def _draft(f: Fmea) -> None:
    if f.status != "draft":
        raise StoreInvalidTransition(f"revision {f.revision} is {f.status}; start a new revision to edit it",
                                     details={"status": f.status, "allowed": ["draft"]})


def replace_rows(s: TenantSession, fmea_id: UUID, items: Sequence[FmeaRowIn], *, title: Optional[str] = None) -> Fmea:
    cur = get_fmea(s, fmea_id)
    _draft(cur)
    execute(s, "delete from fmea_row where fmea_id = :f", f=fmea_id)
    _insert_rows(s, fmea_id, items)
    execute(s, "update fmea set title = :title, updated_at = now() where id = :f", f=fmea_id,
            title=_text(title, "title", 300) if title is not None else cur.title)
    return get_fmea(s, fmea_id)


def fmea_family(s: TenantSession, fmea_id: UUID) -> list[Fmea]:
    cur = get_fmea(s, fmea_id)
    return [_map_fmea(r) for r in rows(s, f"{_FMEA_SELECT} where f.family_id = :fam order by f.id limit :n",
                                       fam=cur.family_id, n=MAX_HISTORY)]


def new_fmea_revision(s: TenantSession, fmea_id: UUID, *, change_note: str) -> Fmea:
    """A draft copy of the latest revision of the family (rows included), labelled with the next letter."""
    cur = get_fmea(s, fmea_id)
    fam = fmea_family(s, fmea_id)
    if any(f.status == "draft" for f in fam):
        raise StoreInvalidTransition("a draft revision of this FMEA is already open", details={"status": "draft"})
    note = _text(change_note, "change_note", 2000)
    latest = get_fmea(s, fam[-1].id)
    nid = uuid7()
    execute(s, "insert into fmea (id, tenant_id, family_id, line_id, machine_id, type, title, revision, change_note, "
               "created_by) values (:id, :t, :fam, :l, :m, :ty, :title, :rev, :note, :u)",
            id=nid, t=s.tenant_id, fam=cur.family_id, l=latest.line_id, m=latest.machine_id, ty=latest.type,
            title=latest.title, rev=next_label("letter", latest.revision), note=note, u=s.user_id)
    _insert_rows(s, nid, [FmeaRowIn(data=r.data, severity=r.severity, occurrence=r.occurrence, detection=r.detection,
                                    rpn=r.rpn, ap=r.ap, source_pfmea_item_id=r.source_pfmea_item_id)
                          for r in latest.rows])
    return get_fmea(s, nid)


def release_fmea(s: TenantSession, fmea_id: UUID, *, approver_name: str) -> Fmea:
    cur = get_fmea(s, fmea_id)
    name = _text(approver_name, "approver_name", 120)
    _draft(cur)
    execute(s, "update fmea set status = 'superseded', updated_at = now() where family_id = :fam and "
               "status = 'released'", fam=cur.family_id)
    execute(s, "update fmea set status = 'released', approver_name = :n, released_by = :u, released_at = now(), "
               "updated_at = now() where id = :id", id=fmea_id, n=name, u=s.user_id)
    return get_fmea(s, fmea_id)


# ---- DOE ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class DoeIn:
    line_id: UUID
    title: str
    factors: list[dict[str, Any]]
    responses: list[dict[str, Any]]
    design: dict[str, Any]
    machine_id: Optional[UUID] = None
    objective: Optional[str] = None


@dataclass(frozen=True)
class DoeStudy:
    id: UUID
    line_id: UUID
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    title: str
    objective: Optional[str]
    factors: list[dict[str, Any]]
    responses: list[dict[str, Any]]
    design: dict[str, Any]
    results: dict[str, Any]
    analysis: Optional[dict[str, Any]]
    status: str
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


_DOE_SELECT = ("select d.id, d.line_id, d.machine_id, m.name as machine_name, d.title, d.objective, d.factors, "
               "d.responses, d.design, d.results, d.analysis, d.status, d.created_by, d.created_at, d.updated_at "
               "from doe_study d left join machine m on m.id = d.machine_id")


def _map_doe(r: Any) -> DoeStudy:
    return DoeStudy(id=r.id, line_id=r.line_id, machine_id=r.machine_id, machine_name=r.machine_name, title=r.title,
                    objective=r.objective, factors=_json(r.factors, []), responses=_json(r.responses, []),
                    design=_json(r.design, {}), results=_json(r.results, {}),
                    analysis=_json(r.analysis, None) if r.analysis is not None else None, status=r.status,
                    created_by=r.created_by, created_at=r.created_at, updated_at=r.updated_at)


def create_study(s: TenantSession, p: DoeIn) -> DoeStudy:
    require_visible(s, "line", p.line_id)
    _machine_on_line(s, p.machine_id, p.line_id)
    did = uuid7()
    execute(s, "insert into doe_study (id, tenant_id, line_id, machine_id, title, objective, factors, responses, "
               "design, created_by) values (:id, :t, :l, :m, :title, :obj, cast(:f as jsonb), cast(:r as jsonb), "
               "cast(:d as jsonb), :u)",
            id=did, t=s.tenant_id, l=p.line_id, m=p.machine_id, title=_text(p.title, "title", 300),
            obj=_text(p.objective, "objective", 2000, required=False), f=json.dumps(p.factors, default=str),
            r=json.dumps(p.responses, default=str), d=json.dumps(p.design, default=str), u=s.user_id)
    return get_study(s, did)


def get_study(s: TenantSession, study_id: UUID) -> DoeStudy:
    r = one_or_none(s, f"{_DOE_SELECT} where d.id = :id", id=study_id)
    if r is None:
        raise StoreNotFound(f"DOE study {study_id} not found", details={"table": "doe_study", "id": str(study_id)})
    return _map_doe(r)


def list_studies(s: TenantSession, line_id: UUID, *, cursor: Optional[str] = None,
                 limit: Optional[int] = None) -> Page[DoeStudy]:
    page = paged_by_id(s, "doe_study", "select id from doe_study", ["line_id = :l"], {"l": line_id}, cursor, limit,
                       lambda r: r.id)
    return Page(items=[get_study(s, i) for i in page.items], next_cursor=page.next_cursor)


def save_results(s: TenantSession, study_id: UUID, *, results: dict[str, Any], analysis: Optional[dict[str, Any]],
                 status: str) -> DoeStudy:
    if status not in DOE_STATUSES:
        raise _bad("status", "unknown status", allowed=list(DOE_STATUSES))
    get_study(s, study_id)
    execute(s, "update doe_study set results = cast(:r as jsonb), analysis = cast(:a as jsonb), status = :st, "
               "updated_at = now() where id = :id", id=study_id, r=json.dumps(results, default=str),
            a=None if analysis is None else json.dumps(analysis, default=str), st=status)
    return get_study(s, study_id)


__all__ = [
    "DOE_STATUSES", "FMEA_TYPES", "KINDS", "REV_SCHEMES", "SECTIONS", "DoeIn", "DoeStudy", "Fmea", "FmeaIn",
    "FmeaRowIn", "FmeaRowRec", "Item", "ItemIn", "KnowledgeSource", "Note", "Revision", "RevisionIn", "Suggestion",
    "SuggestionIn", "add_revision", "add_suggestions", "create_fmea", "create_item", "create_study",
    "decide_suggestion", "find_by_cad_part", "fmea_family", "get_fmea", "get_item", "get_revision", "get_study",
    "get_suggestion", "knowledge", "knowledge_sources", "known_source_keys", "line_export", "list_fmeas",
    "list_for_machine", "list_items", "list_revisions", "list_studies", "list_suggestions", "new_fmea_revision",
    "next_label", "release_fmea", "release_revision", "replace_rows", "restore_section", "save_results",
    "save_section", "section_history", "update_item",
]
