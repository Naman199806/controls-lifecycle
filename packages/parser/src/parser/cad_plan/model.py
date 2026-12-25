"""The layout a person confirmed, in the shape of brief 307's "save a draft" body .

The parser cannot import the API, so these are its own dataclasses with 307's field names. Coordinates are millimetres with
the origin at the drawing's top-left corner, x to the right and y DOWN (the same as the SVG background). A
footprint is the final outline: ``rotation_deg`` (clockwise) says which way the item faces and is already applied.
"""
from __future__ import annotations

import dataclasses
import math
import re
import uuid
from typing import Any, Mapping, Optional, Sequence

from .errors import CadPlanError

KINDS = ("machine", "conveyor", "zone", "label", "wall", "item")
DEFAULT_HEIGHT_MM = {"machine": 2000, "conveyor": 900, "wall": 3000}
MAX_ITEMS = 500
MAX_POINTS = 64                 # corners per footprint (307's limit)


@dataclasses.dataclass(frozen=True)
class LayoutItem:
    id: str
    kind: str                       # machine | conveyor | zone | label | wall
    machine_id: Optional[str]
    label: str
    footprint: list[list[float]]
    height_mm: float
    rotation_deg: float
    z: int
    part: Optional[str] = None      # column, door, aisle or guard, when the drawing's own name says so (brief 352)


#: the same words the 3D view reads (apps/web/features/line-3d/surroundings.ts)
_PARTS = tuple((part, re.compile(words, re.IGNORECASE)) for part, words in (
    ("guard", r"\b(guard|guards|guarding|fence|fencing)\b"), ("door", r"\b(door|doors|doorway)\b"),
    ("column", r"\b(column|columns|pillar)\b"), ("aisle", r"\b(aisle|walkway|gangway)\b")))


def part_of(kind: str, label: str) -> Optional[str]:
    return next((part for part, words in _PARTS if words.search(label)), None) if kind in ("wall", "zone") else None


@dataclasses.dataclass(frozen=True)
class LayoutDraft:
    width_mm: float
    depth_mm: float
    items: list[LayoutItem]
    units: str = "mm"

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def to_draft(width_mm: float, height_mm: float, accepted: Sequence[Mapping[str, Any]]) -> LayoutDraft:
    """The draft from the items a person ticked. A "machine" without a machine of the line becomes a zone."""
    if not (math.isfinite(width_mm) and math.isfinite(height_mm) and width_mm > 0 and height_mm > 0):
        raise CadPlanError("the drawing size must be above zero")
    if len(accepted) > MAX_ITEMS:
        raise CadPlanError(f"at most {MAX_ITEMS} items in one layout")
    items: list[LayoutItem] = []
    used: set[str] = set()
    for z, raw in enumerate(accepted):
        kind, machine = raw.get("kind") or "item", raw.get("machine_id") or None
        if kind not in KINDS:
            raise CadPlanError("unknown item kind")
        if machine:
            if machine in used:
                raise CadPlanError("a machine can be placed only once")
            used.add(machine)
            kind = "machine"
        elif kind in ("machine", "item"):
            kind = "zone"
        points = [[float(x), float(y)] for x, y in raw.get("footprint_mm") or []]
        if not 3 <= len(points) <= MAX_POINTS:
            raise CadPlanError(f"a footprint has 3 to {MAX_POINTS} points")
        if not all(-1 <= x <= width_mm + 1 and -1 <= y <= height_mm + 1 for x, y in points):   # NaN fails too
            raise CadPlanError("a footprint is outside the drawing")
        items.append(LayoutItem(str(uuid.uuid4()), kind, machine, str(raw.get("label") or "")[:120], points,
                                float(raw.get("height_mm") or DEFAULT_HEIGHT_MM.get(kind, 0)),
                                float(raw.get("rotation_deg") or 0) % 360, z,
                                part_of(kind, str(raw.get("label") or ""))))
    return LayoutDraft(float(width_mm), float(height_mm), items)
