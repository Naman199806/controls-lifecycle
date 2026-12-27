"""The line in 3D (brief 342): saved views (``line_view``) and where a person put a part on a machine
(``machine_part_place``). Tenant scoped (RLS). A place is only ever written from a person's own tap; nothing here
suggests or decides one. Read-only toward plant systems.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession

#: Saved views of one kind (a person's own, or the line's) on one line.
MAX_VIEWS = 20
MAX_PLACES = 100


@dataclass(frozen=True)
class View:
    id: UUID
    name: str
    scope: str                      # mine | line
    view: str                       # orbit | top | walk
    position: list[float]
    target: list[float]
    user_id: UUID | None
    created_by_name: str


@dataclass(frozen=True)
class Place:
    catalog_number: str
    x: float
    y: float
    z: float
    placed_by_name: str
    placed_at: datetime


_VIEW = "select id, name, scope, view, position, target, user_id, created_by_name from line_view"


def _view(r: Any) -> View:
    return View(r.id, r.name, r.scope, r.view, list(r.position), list(r.target), r.user_id, r.created_by_name)


def views(s: TenantSession, line_id: UUID, user_id: UUID | None) -> list[View]:
    """My own views of this line and the line's named ones."""
    require_visible(s, "line", line_id)
    return [_view(r) for r in rows(
        s, f"{_VIEW} where line_id = :l and (scope = 'line' or user_id = :u) order by scope desc, lower(name), id "
           "limit 200", l=line_id, u=user_id)]


def add_view(s: TenantSession, line_id: UUID, *, user_id: UUID | None, scope: str, name: str, view: str,
             position: Sequence[float], target: Sequence[float], by: str) -> View:
    """Saving a name again replaces that view."""
    require_visible(s, "line", line_id)
    owner = "scope = 'line'" if scope == "line" else "scope = 'mine' and user_id = :u"
    execute(s, f"delete from line_view where line_id = :l and {owner} and lower(name) = lower(:n)",
            l=line_id, u=user_id, n=name)
    count = one_or_none(s, f"select count(*) as n from line_view where line_id = :l and {owner}", l=line_id, u=user_id)
    if count.n >= MAX_VIEWS:
        raise StoreInvalidInput(f"A line keeps at most {MAX_VIEWS} saved views of one kind. Remove one first.",
                                details={"limit": MAX_VIEWS})
    r = one_or_none(s, "insert into line_view (tenant_id, line_id, user_id, scope, name, view, position, target, "
                       "created_by_name) values (:t, :l, :u, :s, :n, :v, :p, :g, :b) returning id",
                    t=s.tenant_id, l=line_id, u=user_id, s=scope, n=name, v=view, p=list(position), g=list(target), b=by[:120])
    return View(r.id, name, scope, view, list(position), list(target), user_id, by[:120])


def remove_view(s: TenantSession, line_id: UUID, view_id: UUID, *, scope: str, user_id: UUID | None) -> None:
    """Only a view of the kind asked for, and of ``mine`` only my own."""
    mine = "" if scope == "line" else " and user_id = :u"
    gone = one_or_none(s, f"delete from line_view where id = :i and line_id = :l and scope = :s{mine} returning id",
                       i=view_id, l=line_id, s=scope, u=user_id)
    if gone is None:
        raise StoreNotFound(f"saved view {view_id} not found", details={"table": "line_view", "id": str(view_id)})


def places(s: TenantSession, machine_id: UUID) -> list[Place]:
    require_visible(s, "machine", machine_id)
    return [Place(r.catalog_number, r.x, r.y, r.z, r.placed_by_name, r.placed_at) for r in rows(
        s, "select catalog_number, x, y, z, placed_by_name, placed_at from machine_part_place "
           "where machine_id = :m order by catalog_number limit :n", m=machine_id, n=MAX_PLACES)]


def place(s: TenantSession, machine_id: UUID, *, catalog_number: str, x: float, y: float, z: float,
          user_id: UUID | None, name: str) -> None:
    """Put a part here, or move it here."""
    held = places(s, machine_id)
    if len(held) >= MAX_PLACES and all(p.catalog_number != catalog_number for p in held):
        raise StoreInvalidInput(f"A machine shows at most {MAX_PLACES} parts. Remove one first.", details={"limit": MAX_PLACES})
    execute(s, "insert into machine_part_place (tenant_id, machine_id, catalog_number, x, y, z, placed_by, placed_by_name) "
               "values (:t, :m, :c, :x, :y, :z, :u, :n) on conflict (tenant_id, machine_id, catalog_number) do update set "
               "x = excluded.x, y = excluded.y, z = excluded.z, placed_by = excluded.placed_by, "
               "placed_by_name = excluded.placed_by_name, placed_at = now()",
            t=s.tenant_id, m=machine_id, c=catalog_number, x=x, y=y, z=z, u=user_id, n=name[:120])


def remove_place(s: TenantSession, machine_id: UUID, catalog_number: str) -> None:
    require_visible(s, "machine", machine_id)
    execute(s, "delete from machine_part_place where machine_id = :m and catalog_number = :c",
            m=machine_id, c=catalog_number)


__all__ = ["MAX_PLACES", "MAX_VIEWS", "Place", "View", "add_view", "place", "places", "remove_place", "remove_view", "views"]
