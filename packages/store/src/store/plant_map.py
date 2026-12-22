"""Plant map (brief 316): the plant's floor plan, where each line sits on it, and what each line's drawing holds.

The plan and the places are saved together and replaced together. The line drawings are brief 307's published layouts,
read here in one query per kind so a plant of many lines stays one round of reads. Everything is under tenant RLS; the
caller decides who may see which plant. Read-only toward plant systems.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput
from .session import TenantSession

MAX_SHAPES_PER_LINE = 200
Footprint = list[list[float]]


@dataclass(frozen=True)
class Plan:
    width_mm: float
    depth_mm: float
    background_svg: str
    source_name: str
    updated_at: datetime
    places: dict[str, Footprint] = field(default_factory=dict)      # line id -> outline on the plan


@dataclass(frozen=True)
class Shape:
    kind: str                                                       # machine | conveyor
    footprint: Footprint


@dataclass(frozen=True)
class LineDrawing:
    """A line's published layout, cut down to what the plant map draws."""
    width_mm: float
    depth_mm: float
    shapes: list[Shape]


def get(s: TenantSession, plant_id: UUID) -> Optional[Plan]:
    require_visible(s, "plant", plant_id)
    r = one_or_none(s, "select * from plant_plan where plant_id = :p", p=plant_id)
    if r is None:
        return None
    places = {str(x.line_id): x.footprint for x in rows(
        s, "select i.line_id, i.footprint from plant_line_place i join line l on l.id = i.line_id "
           "where i.plant_id = :p and l.plant_id = :p", p=plant_id)}
    return Plan(r.width_mm, r.depth_mm, r.background_svg, r.source_name, r.updated_at, places)


def save(s: TenantSession, plant_id: UUID, *, width_mm: float, depth_mm: float, background_svg: str, source_name: str,
         places: Mapping[UUID, Footprint]) -> Plan:
    """Replace the plant's plan and places. Every placed line must be a line of this plant."""
    require_visible(s, "plant", plant_id)
    here = {r.id for r in rows(s, "select id from line where plant_id = :p", p=plant_id)}
    missing = sorted(str(x) for x in set(places) - here)
    if missing:
        raise StoreInvalidInput("a line on the plan is not in this plant", details={"line_ids": missing})
    execute(s, "delete from plant_plan where plant_id = :p", p=plant_id)            # its places go with it
    execute(s, "insert into plant_plan (plant_id, tenant_id, width_mm, depth_mm, background_svg, source_name, "
               "updated_by) values (:p, :t, :w, :d, :svg, :n, :u)",
            p=plant_id, t=s.tenant_id, w=width_mm, d=depth_mm, svg=background_svg, n=source_name[:200], u=s.user_id)
    for line_id, footprint in places.items():
        # a line that moved here from another plant may still hold a place there
        execute(s, "delete from plant_line_place where line_id = :l", l=line_id)
        execute(s, "insert into plant_line_place (line_id, plant_id, tenant_id, footprint) "
                   "values (:l, :p, :t, cast(:f as jsonb))", l=line_id, p=plant_id, t=s.tenant_id, f=json.dumps(footprint))
    got = get(s, plant_id)
    assert got is not None
    return got


def machines_by_line(s: TenantSession, line_ids: Sequence[UUID]) -> dict[str, list[UUID]]:
    if not line_ids:
        return {}
    out: dict[str, list[UUID]] = {}
    for r in rows(s, "select line_id, id from machine where line_id = any(:ids) order by line_id, id",
                  ids=list(line_ids)):
        out.setdefault(str(r.line_id), []).append(r.id)
    return out


def line_drawings(s: TenantSession, line_ids: Sequence[UUID]) -> dict[str, LineDrawing]:
    """The published layout of each line that has one: its bounds, machines and conveyors."""
    if not line_ids:
        return {}
    got = rows(s, "select distinct on (line_id) id, line_id, width_mm, depth_mm from line_layout "
                  "where line_id = any(:ids) and status = 'published' "
                  "order by line_id, published_at desc, version desc", ids=list(line_ids))
    if not got:
        return {}
    shapes: dict[Any, list[Shape]] = {r.id: [] for r in got}
    for i in rows(s, "select layout_id, kind, footprint from layout_item where layout_id = any(:ids) "
                     "and kind in ('machine', 'conveyor') order by layout_id, z, id", ids=list(shapes)):
        if len(shapes[i.layout_id]) < MAX_SHAPES_PER_LINE:
            shapes[i.layout_id].append(Shape(i.kind, i.footprint))
    return {str(r.line_id): LineDrawing(r.width_mm, r.depth_mm, shapes[r.id]) for r in got}


__all__ = ["LineDrawing", "MAX_SHAPES_PER_LINE", "Plan", "Shape", "get", "line_drawings", "machines_by_line", "save"]
