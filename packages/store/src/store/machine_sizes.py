"""What is known about the size of each machine of a line (brief 352): its 3D model, what its data sheet states, and the
same model drawn on another line of the company. ``rules.machine_sizes`` chooses between them.

Every read is inside the caller's tenant session, so row-level security keeps it to their own company. Read-only toward
plant systems.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional
from uuid import UUID

from ._sql import execute, require_visible, rows
from .session import TenantSession

#: a line is far shorter than this
MAX_MACHINES = 1000
#: manuals read per request, so one press never reads a whole library
MAX_READ = 10


@dataclass(frozen=True)
class Machine:
    id: UUID
    name: str
    category: str
    chosen_shape: Optional[str]
    oem: str
    model: str


@dataclass(frozen=True)
class Model:
    size_mm: list[float]
    turn_deg: int
    tip_x_deg: int
    tip_z_deg: int


@dataclass(frozen=True)
class Sheet:
    width_mm: Optional[int]
    depth_mm: Optional[int]
    height_mm: Optional[int]
    clear_mm: Optional[int]
    page: int
    quote: str


@dataclass(frozen=True)
class Placed:
    """A same-model machine drawn elsewhere, with a size that is not a guess."""
    width_mm: float
    depth_mm: float
    height_mm: float
    machine_name: str
    line_name: str


@dataclass(frozen=True)
class Manual:
    machine_id: UUID
    document_id: UUID
    storage_ref: str


def _key(oem: str, model: str) -> Optional[tuple[str, str]]:
    a, b = oem.strip().lower(), model.strip().lower()
    return (a, b) if a and b else None


def machines(s: TenantSession, line_id: UUID) -> list[Machine]:
    require_visible(s, "line", line_id)
    got = rows(s, "select m.id, m.name, m.category, h.shape, m.oem, m.model from machine m left join machine_shape h "
                  "on h.machine_id = m.id where m.line_id = :line order by lower(m.name), m.id limit :n",
               line=line_id, n=MAX_MACHINES)
    return [Machine(r.id, r.name, r.category or "other", r.shape, r.oem or "", r.model or "") for r in got]


def models(s: TenantSession, line_id: UUID) -> dict[UUID, Model]:
    """The 3D models that were built, by machine."""
    require_visible(s, "line", line_id)
    got = rows(s, "select mm.machine_id, mm.size_mm, mm.turn_deg, mm.tip_x_deg, mm.tip_z_deg from machine_model mm "
                  "join machine m on m.id = mm.machine_id where m.line_id = :line and mm.size_mm is not null",
               line=line_id)
    return {r.machine_id: Model(r.size_mm, r.turn_deg, r.tip_x_deg, r.tip_z_deg) for r in got}


def sheets(s: TenantSession, line_id: UUID) -> dict[UUID, Sheet]:
    """What the data sheets state: the newest manual that gives a size, with the clearance of whichever gives one."""
    require_visible(s, "line", line_id)
    out: dict[UUID, Sheet] = {}
    for r in rows(s, "select d.* from machine_datasheet d join machine m on m.id = d.machine_id "
                     "join document doc on doc.id = d.document_id where m.line_id = :line "
                     "and (d.width_mm is not null or d.clear_mm is not null) "
                     "order by d.machine_id, doc.created_at desc, d.document_id", line=line_id):
        got = Sheet(r.width_mm, r.depth_mm, r.height_mm, r.clear_mm, r.page, r.quote)
        have = out.get(r.machine_id)
        if have is None:
            out[r.machine_id] = got
        elif have.width_mm is None and got.width_mm is not None:
            out[r.machine_id] = Sheet(got.width_mm, got.depth_mm, got.height_mm, have.clear_mm or got.clear_mm,
                                      got.page, got.quote)
        elif have.clear_mm is None and got.clear_mm is not None:
            out[r.machine_id] = Sheet(have.width_mm, have.depth_mm, have.height_mm, got.clear_mm, have.page, have.quote)
    return out


def _own_size(footprint: list[list[float]], rotation_deg: float) -> tuple[float, float]:
    """Width and depth along the item's own sides: its points turned back by its angle."""
    a = math.radians(-rotation_deg)
    cos, sin = math.cos(a), math.sin(a)
    xs = [x * cos - y * sin for x, y in footprint]
    ys = [x * sin + y * cos for x, y in footprint]
    return round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1)


def placed_elsewhere(s: TenantSession, line_id: UUID, wanted: list[Machine]) -> dict[UUID, Placed]:
    """For each wanted machine, one of the same maker and model drawn on another line with a size a person, a 3D model
    or a data sheet gave. Each line's shown drawing is read: the published one, else the newest."""
    require_visible(s, "line", line_id)
    keys = {k for m in wanted if (k := _key(m.oem, m.model))}
    if not keys:
        return {}
    got = rows(s, """
        with shown as (
          select distinct on (line_id) id, line_id from line_layout where line_id <> :line
          order by line_id, published_at desc nulls last, version desc)
        select m.name, m.oem, m.model, l.name as line_name, i.footprint, i.rotation_deg, i.height_mm
        from shown v join layout_item i on i.layout_id = v.id
        join machine m on m.id = i.machine_id and m.line_id = v.line_id join line l on l.id = v.line_id
        where i.size_source in ('model', 'data_sheet', 'set', 'confirmed')
          and lower(btrim(coalesce(m.model, ''))) = any(:models)
        order by l.name, m.name, m.id limit 2000""", line=line_id, models=sorted({k[1] for k in keys}))
    found: dict[tuple[str, str], Placed] = {}
    for r in got:
        k = _key(r.oem or "", r.model or "")
        if k in keys and k not in found:
            found[k] = Placed(*_own_size(r.footprint, r.rotation_deg), r.height_mm, r.name, r.line_name)
    return {m.id: found[k] for m in wanted if (k := _key(m.oem, m.model)) in found}


def unread_manuals(s: TenantSession, line_id: UUID, limit: int = MAX_READ) -> list[Manual]:
    """Manuals of this line's machines nobody has read a size from yet."""
    require_visible(s, "line", line_id)
    got = rows(s, "select mm.machine_id, mm.document_id, doc.storage_path from machine_manual mm "
                  "join machine m on m.id = mm.machine_id join document doc on doc.id = mm.document_id "
                  "where m.line_id = :line and not exists (select 1 from machine_datasheet d "
                  "where d.machine_id = mm.machine_id and d.document_id = mm.document_id) "
                  "order by mm.created_at, mm.document_id limit :n", line=line_id, n=limit)
    return [Manual(r.machine_id, r.document_id, r.storage_path) for r in got]


def save_sheet(s: TenantSession, machine_id: UUID, document_id: UUID, sheet: Optional[Sheet]) -> None:
    """Keep what was read; None records that the manual states nothing, so it is not read again."""
    require_visible(s, "machine", machine_id)
    require_visible(s, "document", document_id)
    x = sheet or Sheet(None, None, None, None, 0, "")
    execute(s, "insert into machine_datasheet (tenant_id, machine_id, document_id, width_mm, depth_mm, height_mm, "
               "clear_mm, page, quote) values (:t, :m, :d, :w, :dp, :h, :c, :p, :q) on conflict do nothing",
            t=s.tenant_id, m=machine_id, d=document_id, w=x.width_mm, dp=x.depth_mm, h=x.height_mm, c=x.clear_mm,
            p=x.page, q=x.quote[:300])


__all__ = ["MAX_MACHINES", "MAX_READ", "Machine", "Manual", "Model", "Placed", "Sheet", "machines", "models",
           "placed_elsewhere", "save_sheet", "sheets", "unread_manuals"]
