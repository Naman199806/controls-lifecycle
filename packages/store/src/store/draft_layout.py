"""The draft layout of a line with no floor plan (brief 343): what the rule needs to know, and whether the line's
drawing is still "not to scale".

The drawing itself is an ordinary layout version (``store.layout``); ``line_draft_layout`` only remembers that the rule
made it, the order a person approved and where each size came from, who confirmed sizes and places, and the version
that replaced it with a real floor plan. A version counts as not to scale when it, or the version it was restored from,
is older than that replacement and nobody has confirmed. Read-only toward plant systems.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID

from . import layout
from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .session import TenantSession

#: the rule takes at most this many; one more is read so a longer line is refused, not cut
MAX_MACHINES = 1001


@dataclass(frozen=True)
class Machine:
    id: UUID
    name: str
    category: str
    chosen_shape: Optional[str]


@dataclass(frozen=True)
class State:
    order: list[dict]                       # {"machine_id", "place"}
    sizes: list[dict]                       # {"machine_id", "shape", "width_mm", "depth_mm", "height_mm", "source"}
    from_version: int
    made_by_name: Optional[str]
    made_at: datetime
    confirmed_by_name: Optional[str]
    confirmed_at: Optional[datetime]
    replaced_version: Optional[int]


@dataclass(frozen=True)
class Status:
    state: Optional[State]
    has_drawing: bool
    published: Optional[int]                # the current layout's version
    newest: Optional[int]
    published_not_to_scale: bool
    newest_not_to_scale: bool

    @property
    def can_draft(self) -> bool:
        """No drawing yet, or the only drawing work is an unconfirmed draft that may be drawn again."""
        if not self.has_drawing:
            return True
        return self.state is not None and self.state.confirmed_at is None and self.state.replaced_version is None


def machines(s: TenantSession, line_id: UUID) -> list[Machine]:
    require_visible(s, "line", line_id)
    got = rows(s, "select m.id, m.name, m.category, h.shape from machine m left join machine_shape h "
                  "on h.machine_id = m.id where m.line_id = :line order by lower(m.name), m.id limit :n",
               line=line_id, n=MAX_MACHINES)
    return [Machine(r.id, r.name, r.category or "other", r.shape) for r in got]


def station_order(s: TenantSession, line_id: UUID) -> list[UUID]:
    """Machine ids in the line setup's station order (brief 196); empty when the line was not set up that way."""
    require_visible(s, "line", line_id)
    return [r.machine_id for r in rows(
        s, "select sm.machine_id from station_machine sm join line_station st on st.id = sm.station_id "
           "where st.line_id = :line order by st.position, sm.position, sm.machine_id limit :n",
        line=line_id, n=MAX_MACHINES)]


def _state(s: TenantSession, line_id: UUID) -> Optional[State]:
    r = one_or_none(s, "select * from line_draft_layout where line_id = :line", line=line_id)
    if r is None:
        return None
    return State(r.order_entries, r.sizes, r.from_version, r.made_by_name, r.made_at, r.confirmed_by_name,
                 r.confirmed_at, r.replaced_version)


def status(s: TenantSession, line_id: UUID) -> Status:
    require_visible(s, "line", line_id)
    state = _state(s, line_id)
    versions = {r.version: r for r in rows(s, "select version, status, restored_from, published_at from line_layout "
                                              "where line_id = :line", line=line_id)}
    newest = max(versions, default=None)
    published = max((r for r in versions.values() if r.status == "published"),
                    key=lambda r: (r.published_at, r.version), default=None)
    published = None if published is None else published.version

    def not_to_scale(v: Optional[int]) -> bool:
        if v is None or state is None or state.confirmed_at is not None:
            return False
        seen = set()
        while v in versions and versions[v].restored_from and v not in seen:
            seen.add(v)
            v = versions[v].restored_from
        return v >= state.from_version and (state.replaced_version is None or v < state.replaced_version)

    return Status(state, bool(versions), published, newest, not_to_scale(published), not_to_scale(newest))


def create(s: TenantSession, line_id: UUID, drawing: layout.Drawing, *, order: list[dict], sizes: list[dict],
           fallback_name: Optional[str]) -> int:
    """Save the rule's drawing as the line's next draft version and remember it is not to scale."""
    require_visible(s, "line", line_id)
    layout._lock(s, line_id)
    before = status(s, line_id)
    if not before.can_draft:
        raise StoreInvalidTransition("this line already has a drawing; change it in the layout editor")
    version = layout.save_draft(s, line_id, drawing).info.version
    execute(s, """insert into line_draft_layout (line_id, tenant_id, order_entries, sizes, from_version, made_by,
                    made_by_name)
                  values (:line, :t, cast(:o as jsonb), cast(:sizes as jsonb), :v, :u, coalesce(
                    (select display_name from tenant_member where tenant_id = :t and user_id = :u), :name))
                  on conflict (line_id) do update set order_entries = excluded.order_entries, sizes = excluded.sizes,
                    made_by = excluded.made_by, made_by_name = excluded.made_by_name, made_at = now()""",
            line=line_id, t=s.tenant_id, o=json.dumps(order), sizes=json.dumps(sizes), v=version, u=s.user_id,
            name=(fallback_name or None) and fallback_name[:200])
    return version


def confirm(s: TenantSession, line_id: UUID, *, fallback_name: Optional[str]) -> None:
    """A person says the sizes and places are right: the drawing is to scale from here on."""
    now = status(s, line_id)
    if now.state is None or now.state.replaced_version is not None:
        raise StoreNotFound("this line has no draft to confirm", details={"line_id": str(line_id)})
    execute(s, """update line_draft_layout set confirmed_at = now(), confirmed_by = :u, confirmed_by_name = coalesce(
                    (select display_name from tenant_member where tenant_id = :t and user_id = :u), :name)
                  where line_id = :line and confirmed_at is null""",
            line=line_id, t=s.tenant_id, u=s.user_id, name=(fallback_name or None) and fallback_name[:200])
    # the person said the sizes are right: the rule's guesses on this line are guesses no longer (brief 352)
    execute(s, "update layout_item i set size_source = 'confirmed' from line_layout v where v.id = i.layout_id "
               "and v.line_id = :line and v.version >= :v and i.size_source = 'guess'",
            line=line_id, v=now.state.from_version)


def replaced(s: TenantSession, line_id: UUID, version: int) -> None:
    """``version`` holds a real floor plan: it and everything after it is drawn from the plan."""
    now = status(s, line_id)
    if one_or_none(s, "select 1 from line_layout where line_id = :line and version = :v", line=line_id, v=version) is None:
        raise StoreNotFound(f"layout version {version} not found", details={"line_id": str(line_id)})
    if now.state is None:
        return
    if version <= now.state.from_version:
        raise StoreInvalidInput("the draft cannot be replaced by itself")
    execute(s, "update line_draft_layout set replaced_version = coalesce(replaced_version, :v) where line_id = :line",
            line=line_id, v=version)


def lines_not_to_scale(s: TenantSession, plant_id: UUID) -> list[UUID]:
    """The lines of a plant whose shown drawing (published, else newest) is still a draft."""
    require_visible(s, "plant", plant_id)
    ids = [r.line_id for r in rows(s, "select d.line_id from line_draft_layout d join line l on l.id = d.line_id "
                                      "where l.plant_id = :p and d.confirmed_at is null order by d.line_id limit 500",
                                   p=plant_id)]
    out = []
    for line_id in ids:
        now = status(s, line_id)
        if now.published_not_to_scale if now.published is not None else now.newest_not_to_scale:
            out.append(line_id)
    return out


__all__ = ["MAX_MACHINES", "Machine", "State", "Status", "confirm", "create", "lines_not_to_scale", "machines",
           "replaced", "station_order", "status"]
