"""Line layout (brief 307): versions of a line's drawing, in millimetres.

A save is a new version with who and when, except that the person who saved the newest draft may write over it. A
save that says which draft it saw is refused when that draft has moved on (brief 324), so nobody's work is replaced
unseen. A
published version is never edited: publishing stamps it, and the line's current layout is the version stamped last. Restoring copies an old version into a new one. The fixed validation
rules live in ``rules.layout_checks``; the caller runs them. This module only checks what the database cannot: that the
line, its machines and the background document are the caller's own (foreign keys bypass RLS).
Read-only toward plant systems.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreDraftChanged, StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

_CURSOR = "layout_version"


@dataclass(frozen=True)
class Item:
    id: UUID
    kind: str
    footprint: list[list[float]]
    machine_id: Optional[UUID] = None
    label: str = ""
    height_mm: float = 0.0
    rotation_deg: float = 0.0
    z: int = 0
    locked: bool = False                         # stays put in the editor until unlocked (brief 350)
    machine_name: Optional[str] = None          # read only: the machine's name today
    part: Optional[str] = None                  # brief 352: column, door, aisle, ... on a wall or zone
    size_source: Optional[str] = None           # where a machine's size came from; "guess" until a person says
    size_note: str = ""
    clear_mm: float = 0.0                       # clear space round a machine for service; 0 is off


@dataclass(frozen=True)
class Belt:
    item_id: UUID                                # a conveyor item of the same drawing
    width_mm: float = 500.0
    corners: list[list[float]] = field(default_factory=list)   # corners a person dragged, kept when it re-routes


@dataclass(frozen=True)
class Link:
    id: UUID
    from_item: UUID
    to_item: UUID
    kind: str = "product"
    buffer_units: Optional[int] = None
    path: list[list[float]] = field(default_factory=list)
    belt: Optional[Belt] = None                  # brief 351: the conveyor that draws this link; None for a bare link


@dataclass(frozen=True)
class Background:
    document_id: UUID
    x_mm: float = 0.0
    y_mm: float = 0.0
    rotation_deg: float = 0.0
    mm_per_unit: float = 1.0


@dataclass(frozen=True)
class Drawing:
    """What a person saves: the whole layout, not a patch."""

    width_mm: float
    depth_mm: float
    units: str = "mm"
    origin_x_mm: float = 0.0
    origin_y_mm: float = 0.0
    rotation_deg: float = 0.0
    background: Optional[Background] = None
    note: str = ""
    items: list[Item] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)


@dataclass(frozen=True)
class Version:
    version: int
    status: str
    note: str
    restored_from: Optional[int]
    created_by: Optional[UUID]
    created_at: datetime
    published_by: Optional[UUID]
    published_at: Optional[datetime]
    current: bool
    revision: int = 1                           # saves made to this version
    created_by_name: Optional[str] = None       # who saved it last, when the company knows their name
    name: str = ""                              # what a person calls this version (brief 353)
    version_note: str = ""
    published_by_name: Optional[str] = None


@dataclass(frozen=True)
class Layout:
    info: Version
    drawing: Drawing


# org_person.id is the user's id; a team's copy of the name fills in when the org chart has none.
def _person(column: str) -> str:
    """The name the company knows a user by: the org chart's, else a team's copy, else the email."""
    return (f"coalesce((select p.name from org_person p where p.tenant_id = l.tenant_id and p.id = l.{column}), "
            f"(select m.user_name from team_member m where m.tenant_id = l.tenant_id and m.user_id = l.{column} limit 1), "
            f"(select p.email from org_person p where p.tenant_id = l.tenant_id and p.id = l.{column}))")


_ROWS = (f"select l.*, {_person('created_by')} as created_by_name, {_person('published_by')} as published_by_name "
         "from line_layout l where l.line_id = :line")


_CURRENT_SQL = ("select version from line_layout where line_id = :line and status = 'published' "
                "order by published_at desc, version desc limit 1")


def _current_version(s: TenantSession, line_id: UUID) -> Optional[int]:
    r = one_or_none(s, _CURRENT_SQL, line=line_id)
    return None if r is None else r.version


def _info(r: Any, current: Optional[int]) -> Version:
    return Version(r.version, r.status, r.note, r.restored_from, r.created_by, r.created_at, r.published_by,
                   r.published_at, r.version == current, r.revision, r.created_by_name,
                   r.name, r.version_note, r.published_by_name)


def _row(s: TenantSession, line_id: UUID, version: int) -> Any:
    r = one_or_none(s, _ROWS + " and l.version = :v", line=line_id, v=version)
    if r is None:
        raise StoreNotFound(f"layout version {version} not found", details={"line_id": str(line_id), "version": version})
    return r


def _belt(raw: Optional[dict]) -> Optional[Belt]:
    return None if raw is None else Belt(UUID(raw["item_id"]), raw["width_mm"], raw.get("corners", []))


def _load(s: TenantSession, r: Any, current: Optional[int]) -> Layout:
    items = [Item(id=i.id, kind=i.kind, footprint=i.footprint, machine_id=i.machine_id, label=i.label,
                  height_mm=i.height_mm, rotation_deg=i.rotation_deg, z=i.z, locked=i.locked, machine_name=i.machine_name,
                  part=i.part, size_source=i.size_source, size_note=i.size_note, clear_mm=i.clear_mm)
             for i in rows(s, "select i.*, m.name as machine_name from layout_item i left join machine m "
                              "on m.id = i.machine_id where i.layout_id = :l order by i.z, i.id", l=r.id)]
    links = [Link(id=x.id, from_item=x.from_item, to_item=x.to_item, kind=x.kind, buffer_units=x.buffer_units,
                  path=x.path, belt=_belt(x.belt))
             for x in rows(s, "select * from layout_link where layout_id = :l order by id", l=r.id)]
    bg = None
    if r.background_document_id is not None:
        bg = Background(r.background_document_id, r.bg_x_mm, r.bg_y_mm, r.bg_rotation_deg, r.bg_mm_per_unit)
    drawing = Drawing(width_mm=r.width_mm, depth_mm=r.depth_mm, units=r.units, origin_x_mm=r.origin_x_mm,
                      origin_y_mm=r.origin_y_mm, rotation_deg=r.rotation_deg, background=bg, note=r.note,
                      items=items, links=links)
    return Layout(_info(r, current), drawing)


def current(s: TenantSession, line_id: UUID) -> Optional[Layout]:
    """The published layout of the line, or None when nothing is published yet."""
    require_visible(s, "line", line_id)
    v = _current_version(s, line_id)
    return None if v is None else _load(s, _row(s, line_id, v), v)


def get(s: TenantSession, line_id: UUID, version: int) -> Layout:
    require_visible(s, "line", line_id)
    return _load(s, _row(s, line_id, version), _current_version(s, line_id))


def list_versions(s: TenantSession, line_id: UUID, *, cursor: Optional[str] = None,
                  limit: Optional[int] = None) -> Page[Version]:
    """Newest first."""
    require_visible(s, "line", line_id)
    n = clamp_limit(limit)
    key = decode_cursor(_CURSOR, cursor)
    before = None
    if key is not None:
        try:
            before = int(key[0])
        except (IndexError, ValueError):
            raise StoreInvalidInput("invalid pagination cursor") from None
    cur = _current_version(s, line_id)
    got = rows(s, _ROWS + " and (cast(:before as int) is null or l.version < :before) order by l.version desc limit :lim",
               line=line_id, before=before, lim=n + 1)
    nxt = encode_cursor(_CURSOR, [got[n - 1].version]) if len(got) > n else None
    return Page(items=[_info(r, cur) for r in got[:n]], next_cursor=nxt)


def _require_own(s: TenantSession, line_id: UUID, drawing: Drawing) -> None:
    wanted = {i.machine_id for i in drawing.items if i.machine_id is not None}
    if wanted:
        found = {r.id for r in rows(s, "select id from machine where line_id = :line and id = any(:ids)",
                                    line=line_id, ids=list(wanted))}
        missing = sorted(str(m) for m in wanted - found)
        if missing:
            raise StoreInvalidInput("a machine on the layout is not on this line", details={"machine_ids": missing})
    if drawing.background is not None:
        require_visible(s, "document", drawing.background.document_id)


def _lock(s: TenantSession, line_id: UUID) -> None:
    """One writer per line at a time, so two saves cannot take the same version number."""
    execute(s, "select pg_advisory_xact_lock(hashtextextended(:k, 307))", k=str(line_id))


def _insert(s: TenantSession, line_id: UUID, d: Drawing, restored_from: Optional[int]) -> int:
    _lock(s, line_id)
    version = one_or_none(s, "select coalesce(max(version), 0) + 1 as v from line_layout where line_id = :line",
                          line=line_id).v
    lid = uuid7()
    bg = d.background
    execute(s, "insert into line_layout (id, tenant_id, line_id, version, units, origin_x_mm, origin_y_mm, "
               "rotation_deg, width_mm, depth_mm, background_document_id, bg_x_mm, bg_y_mm, bg_rotation_deg, "
               "bg_mm_per_unit, note, restored_from, created_by) values (:id, :t, :line, :v, :units, :ox, :oy, :rot, "
               ":w, :d, :doc, :bx, :by, :brot, :bscale, :note, :rf, :u)",
            id=lid, t=s.tenant_id, line=line_id, v=version, units=d.units, ox=d.origin_x_mm, oy=d.origin_y_mm,
            rot=d.rotation_deg, w=d.width_mm, d=d.depth_mm, doc=bg.document_id if bg else None,
            bx=bg.x_mm if bg else 0, by=bg.y_mm if bg else 0, brot=bg.rotation_deg if bg else 0,
            bscale=bg.mm_per_unit if bg else 1, note=d.note, rf=restored_from, u=s.user_id)
    _write_contents(s, lid, d)
    return version


def _write_contents(s: TenantSession, lid: UUID, d: Drawing) -> None:
    for i in d.items:
        execute(s, "insert into layout_item (layout_id, id, tenant_id, kind, machine_id, label, footprint, height_mm, "
                   "rotation_deg, z, locked, part, size_source, size_note, clear_mm) values (:l, :id, :t, :kind, :m, :label, "
                   "cast(:fp as jsonb), :h, :rot, :z, :locked, :part, :src, :note, :clear)",
                l=lid, id=i.id, t=s.tenant_id, kind=i.kind, m=i.machine_id, label=i.label,
                fp=json.dumps(i.footprint), h=i.height_mm, rot=i.rotation_deg, z=i.z, locked=i.locked,
                part=i.part, src=i.size_source, note=i.size_note, clear=i.clear_mm)
    for x in d.links:
        execute(s, "insert into layout_link (layout_id, id, tenant_id, from_item, to_item, kind, buffer_units, path, belt) "
                   "values (:l, :id, :t, :f, :to, :kind, :b, cast(:path as jsonb), cast(:belt as jsonb))",
                l=lid, id=x.id, t=s.tenant_id, f=x.from_item, to=x.to_item, kind=x.kind, b=x.buffer_units,
                path=json.dumps(x.path),
                belt=None if x.belt is None else json.dumps({"item_id": str(x.belt.item_id), "width_mm": x.belt.width_mm,
                                                              "corners": x.belt.corners}))


def _changed() -> StoreDraftChanged:
    return StoreDraftChanged("this draft was changed somewhere else since you opened it")


def save_draft(s: TenantSession, line_id: UUID, drawing: Drawing, *,
               seen: Optional[tuple[int, int]] = None) -> Layout:
    """Store the drawing as the line's next version, a draft. The caller has run the save-blocking rules. ``seen`` is
    the (version, revision) of the newest version the caller knew of, (0, 0) for none."""
    require_visible(s, "line", line_id)
    _require_own(s, line_id, drawing)
    if seen is not None:
        _lock(s, line_id)
        r = one_or_none(s, "select version, revision from line_layout where line_id = :line "
                           "order by version desc limit 1", line=line_id)
        if seen != ((r.version, r.revision) if r else (0, 0)):
            raise _changed()
    return get(s, line_id, _insert(s, line_id, drawing, None))


def update_draft(s: TenantSession, line_id: UUID, version: int, d: Drawing, *,
                 revision: Optional[int] = None) -> Layout:
    """Write over a draft (brief 317: autosave adds no version). Only the line's newest version, only while it is a
    draft, and only by the person who saved it; anything else is history and stays as it is."""
    require_visible(s, "line", line_id)
    _require_own(s, line_id, d)
    _lock(s, line_id)
    r = _row(s, line_id, version)
    if revision is not None and r.revision != revision:
        raise _changed()
    newest = one_or_none(s, "select max(version) as v from line_layout where line_id = :line", line=line_id).v
    if r.status != "draft" or r.created_by != s.user_id or version != newest:
        raise StoreInvalidTransition(f"version {version} cannot be changed; save a new draft",
                                     details={"version": version})
    bg = d.background
    execute(s, "update line_layout set units = :units, origin_x_mm = :ox, origin_y_mm = :oy, rotation_deg = :rot, "
               "width_mm = :w, depth_mm = :d, background_document_id = :doc, bg_x_mm = :bx, bg_y_mm = :by, "
               "bg_rotation_deg = :brot, bg_mm_per_unit = :bscale, note = :note, created_at = clock_timestamp(), revision = revision + 1 "
               "where id = :id and status = 'draft'",
            id=r.id, units=d.units, ox=d.origin_x_mm, oy=d.origin_y_mm, rot=d.rotation_deg, w=d.width_mm,
            d=d.depth_mm, doc=bg.document_id if bg else None, bx=bg.x_mm if bg else 0, by=bg.y_mm if bg else 0,
            brot=bg.rotation_deg if bg else 0, bscale=bg.mm_per_unit if bg else 1, note=d.note)
    execute(s, "delete from layout_link where layout_id = :l", l=r.id)
    execute(s, "delete from layout_item where layout_id = :l", l=r.id)
    _write_contents(s, r.id, d)
    return get(s, line_id, version)


def background_ref(s: TenantSession, line_id: UUID, document_id: UUID) -> str:
    """Where the bytes of a background are, only for a document some version of this line's drawing uses."""
    require_visible(s, "line", line_id)
    r = one_or_none(s, "select d.storage_path from document d join line_layout l on l.background_document_id = d.id "
                       "where l.line_id = :line and d.id = :doc limit 1", line=line_id, doc=document_id)
    if r is None:
        raise StoreNotFound("this layout has no such background", details={"line_id": str(line_id)})
    return r.storage_path


def publish(s: TenantSession, line_id: UUID, version: int) -> Layout:
    """Make a draft the current layout. A version is published once; to go back, restore it."""
    require_visible(s, "line", line_id)
    _lock(s, line_id)
    if _row(s, line_id, version).status != "draft":
        raise StoreInvalidTransition(f"version {version} is already published; restore it to use it again",
                                     details={"version": version})
    execute(s, "update line_layout set status = 'published', published_at = clock_timestamp(), published_by = :u "
               "where line_id = :line and version = :v", u=s.user_id, line=line_id, v=version)
    execute(s, "update line_layout_review set status = 'published', decided_by = :u, decided_at = clock_timestamp() "
               "where line_id = :line and status in ('open', 'sent_back') and version <= :v",
            u=s.user_id, line=line_id, v=version)
    return get(s, line_id, version)


def set_name(s: TenantSession, line_id: UUID, version: int, name: str, version_note: str) -> Version:
    """What a version is called and why. The drawing and its history are not touched, so a published one can be named."""
    require_visible(s, "line", line_id)
    _row(s, line_id, version)
    execute(s, "update line_layout set name = :n, version_note = :note where line_id = :line and version = :v",
            n=name.strip(), note=version_note.strip(), line=line_id, v=version)
    return _info(_row(s, line_id, version), _current_version(s, line_id))


# ---- send to someone who may publish (brief 353) ---------------------------------------------------------------

@dataclass(frozen=True)
class Review:
    id: UUID
    version: int
    revision: int
    status: str
    note: str
    reply: str
    routed_to: list[UUID]
    requested_by: Optional[UUID]
    requested_at: datetime
    decided_by: Optional[UUID]
    decided_at: Optional[datetime]
    requested_by_name: Optional[str] = None
    decided_by_name: Optional[str] = None
    routed_to_names: list[str] = field(default_factory=list)


_REVIEWS = (f"select l.*, {_person('requested_by')} as requested_by_name, {_person('decided_by')} as decided_by_name, "
            "(select array_agg(p.name order by p.name) from org_person p where p.tenant_id = l.tenant_id "
            "and p.id = any(l.routed_to)) as routed_to_names from line_layout_review l where l.line_id = :line")


def _review(r: Any) -> Review:
    return Review(r.id, r.version, r.revision, r.status, r.note, r.reply, list(r.routed_to or []), r.requested_by,
                  r.requested_at, r.decided_by, r.decided_at, r.requested_by_name, r.decided_by_name,
                  [n for n in (r.routed_to_names or []) if n])


def pending_review(s: TenantSession, line_id: UUID) -> Optional[Review]:
    """The request still waiting, or the last one sent back and not yet followed by another."""
    require_visible(s, "line", line_id)
    r = one_or_none(s, _REVIEWS + " and l.status <> 'replaced' order by l.requested_at desc limit 1", line=line_id)
    return None if r is None or r.status == "published" else _review(r)


def request_review(s: TenantSession, line_id: UUID, version: int, note: str, routed_to: list[UUID]) -> Review:
    require_visible(s, "line", line_id)
    _lock(s, line_id)
    row = _row(s, line_id, version)
    if row.status != "draft":
        raise StoreInvalidTransition(f"version {version} is already published", details={"version": version})
    execute(s, "update line_layout_review set status = 'replaced' where line_id = :line and status in ('open', 'sent_back')",
            line=line_id)
    execute(s, "insert into line_layout_review (id, tenant_id, line_id, version, revision, note, routed_to, requested_by, "
               "requested_at) values (:id, :t, :line, :v, :r, :note, cast(:to as uuid[]), :u, clock_timestamp())",
            id=uuid7(), t=s.tenant_id, line=line_id, v=version, r=row.revision, note=note.strip(),
            to=[str(u) for u in routed_to], u=s.user_id)
    got = pending_review(s, line_id)
    assert got is not None
    return got


def send_back(s: TenantSession, line_id: UUID, review_id: UUID, reply: str) -> Review:
    require_visible(s, "line", line_id)
    r = one_or_none(s, "update line_layout_review set status = 'sent_back', reply = :reply, decided_by = :u, "
                       "decided_at = clock_timestamp() where id = :id and line_id = :line and status = 'open' "
                       "returning id", reply=reply.strip(), u=s.user_id, id=review_id, line=line_id)
    if r is None:
        raise StoreNotFound("that request is not waiting any more", details={"line_id": str(line_id)})
    got = pending_review(s, line_id)
    assert got is not None
    return got


def restore(s: TenantSession, line_id: UUID, version: int) -> Layout:
    """Copy an old version into a new draft (history is kept). Publish it to make it current."""
    old = get(s, line_id, version).drawing
    # a machine that left the line or was deleted since cannot come back with the drawing
    here = {r.id for r in rows(s, "select id from machine where line_id = :line", line=line_id)}
    items = [replace(i, machine_id=i.machine_id if i.machine_id in here else None) for i in old.items]
    return get(s, line_id, _insert(s, line_id, replace(old, items=items), version))


__all__ = ["Background", "Belt", "Drawing", "Item", "Layout", "Link", "Review", "Version", "background_ref", "current",
           "get", "list_versions", "pending_review", "publish", "request_review", "restore", "save_draft", "send_back",
           "set_name", "update_draft"]


# ---- areas of a line (brief 340) ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Areas:
    """What a person approved: the line's areas in flow order. Empty when nothing is approved yet."""

    areas: list[dict] = field(default_factory=list)         # {"id", "name", "machine_ids": [str]}
    approved_at: Optional[datetime] = None
    approved_by_name: Optional[str] = None


def areas(s: TenantSession, line_id: UUID) -> Areas:
    require_visible(s, "line", line_id)
    r = one_or_none(s, "select a.areas, a.approved_at, coalesce(p.name, (select m.user_name from team_member m "
                       "where m.tenant_id = a.tenant_id and m.user_id = a.approved_by limit 1), p.email) as name "
                       "from line_area a left join org_person p on p.tenant_id = a.tenant_id and p.id = a.approved_by "
                       "where a.line_id = :line", line=line_id)
    return Areas() if r is None else Areas(r.areas, r.approved_at, r.name)


def save_areas(s: TenantSession, line_id: UUID, wanted: list[dict]) -> Areas:
    """Keep these as the line's approved areas; an empty list goes back to the suggestion. Every machine must be on the
    line and in one area only."""
    require_visible(s, "line", line_id)
    ids = [str(m) for a in wanted for m in a["machine_ids"]]
    if len(ids) != len(set(ids)):
        raise StoreInvalidInput("a machine is in two areas")
    if len({a["id"] for a in wanted}) != len(wanted):
        raise StoreInvalidInput("two areas have the same id")
    if ids:
        found = rows(s, "select id from machine where line_id = :line and id = any(cast(:ids as uuid[]))",
                     line=line_id, ids=ids)
        if len(found) != len(ids):
            raise StoreInvalidInput("a machine in these areas is not on this line")
    if not wanted:
        execute(s, "delete from line_area where line_id = :line", line=line_id)
    else:
        execute(s, "insert into line_area (line_id, tenant_id, areas, approved_by) "
                   "values (:line, :tenant, cast(:areas as jsonb), :by) on conflict (line_id) do update "
                   "set areas = excluded.areas, approved_by = excluded.approved_by, approved_at = now()",
                line=line_id, tenant=s.tenant_id, areas=json.dumps(wanted), by=s.user_id)
    return areas(s, line_id)
