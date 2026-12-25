"""The import preview: everything a person needs to confirm, as plain data. Writes nothing."""
from __future__ import annotations

from html import escape
from pathlib import PurePath
from typing import Any, Optional, Sequence

from .errors import CadPlanError
from .model import MAX_POINTS
from .raster import Calibration, preview_raster
from .reader import UNIT_MM, Drawing, Point, read_dxf
from .suggest import (BACKGROUND_LAYERS, CONVEYOR_LAYERS, DEFAULT_MACHINE_LAYERS, Item, bbox, height_of, kind_of,
                      match_items, name_items, on_layer, propose)

MAX_SVG_CHARS = 4_000_000


def preview_plan(data: bytes, filename: str, machines: Sequence[tuple[str, str]], *, units: Optional[str] = None,
                 machine_layers: Optional[Sequence[str]] = None,
                 calibration: Optional[Calibration] = None) -> dict[str, Any]:
    """``machines`` is the line's (id, name) list. An image or PDF is a background only (with calibration)."""
    ext = PurePath(filename).suffix.lower()
    if ext in (".png", ".jpg", ".jpeg", ".pdf"):
        return preview_raster(data, calibration)
    if ext not in (".dxf", ".dwg"):
        raise CadPlanError("upload a DXF drawing, or a PNG, JPEG or PDF plan as a background")
    layers = [p.strip() for p in (machine_layers or []) if p.strip()] or list(DEFAULT_MACHINE_LAYERS)
    d = read_dxf(data, units)
    items = propose(d, layers)
    labels = [t for t in d.texts if not on_layer(t.layer, BACKGROUND_LAYERS)]
    used = {id(labels[i]) for i in name_items(items, labels)}
    match_items(items, machines)
    return _result(d, items, used, machines, layers)


def _result(d: Drawing, items: list[Item], used: set[int], machines, layers: list[str]) -> dict[str, Any]:
    every: list[Point] = [p for s in d.shapes for p in s.points] + [t.at for t in d.texts]
    every += [p for i in d.inserts for p in i.corners] + [p for it in items for p in it.outline]
    if not every:
        raise CadPlanError("the drawing's model space holds nothing that can be read")
    x0, y0, x1, y1 = bbox(every)

    def at(p: Point) -> list[float]:                      # origin top-left, y down
        return [round(p[0] - x0, 1), round(y1 - p[1], 1)]

    width, height = round(x1 - x0, 1), round(y1 - y0, 1)
    items.sort(key=lambda it: (-bbox(it.outline)[3], bbox(it.outline)[0]))     # top to bottom, left to right
    warnings = list(d.warnings)
    for it in items:
        if len(it.outline) > MAX_POINTS:                  # more corners than a layout stores: use its box
            x1, y1, x2, y2 = bbox(it.outline)
            it.outline = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
            warnings.append(f"an outline with more than {MAX_POINTS} corners is shown as its bounding box")
    out_items = [{
        "key": f"item-{z + 1}", "kind": kind_of(it), "layer": it.layer, "block": it.block,
        "name": it.names[0] if it.names else "", "footprint_mm": [at(p) for p in it.outline],
        "path_mm": [at(p) for p in it.path] if it.path else None,
        "rotation_deg": round(-it.rotation_deg % 360, 1), "height_mm": height_of(it), "z_order": z,
        "suggested": bool(it.machine_layer or it.conveyor or it.machine_id), "machine_id": it.machine_id,
        "machine_name": it.machine_name, "match": it.match, "score": it.score,
    } for z, it in enumerate(items)]
    if not any(on_layer(name, layers) for name in d.layers):
        warnings.append(f"no machine layer ({', '.join(layers)}) in this drawing: name the layer that holds the "
                        "machines, or tick the block items yourself")
    matched = {i["machine_id"] for i in out_items}
    svg = _svg(d, {it.shape for it in items}, {it.insert for it in items}, used, at, (width, height), warnings)
    return {
        "source": "dxf",
        "units": {"name": d.units, "source": d.units_source, "mm_per_unit": UNIT_MM[d.units]},
        "needs": ["units"] if d.units_source == "assumed" else [],
        "width_mm": width, "height_mm": height,
        "layers": [{"name": n, "entities": c, "role": "machine" if on_layer(n, layers) else
                    "conveyor" if on_layer(n, CONVEYOR_LAYERS) else "background"} for n, c in sorted(d.layers.items())],
        "items": out_items,
        "machines_unmatched": [name for mid, name in machines if mid not in matched],
        "background_svg": svg, "warnings": warnings,
    }


#: What a line of the drawing behind is, by words in its layer's name (brief 339: the 3D view raises them). Guard
#: comes first: a "machine guard" layer is a guard.
LINE_KINDS = (("guard", ("GUARD", "FENCE")), ("column", ("COLUMN",)), ("door", ("DOOR",)), ("wall", ("WALL",)),
              ("aisle", ("AISLE", "WALKWAY", "GANGWAY")))


def _kind_of_line(layer: str) -> Optional[str]:
    return next((kind for kind, words in LINE_KINDS if on_layer(layer, words)), None)


def _fmt(v: float) -> str:
    return str(int(v)) if v == int(v) else f"{v:.1f}"


def _svg(d: Drawing, skip_shapes: set, skip_inserts: set, used: set[int], at, size_mm: tuple[float, float],
         warnings: list[str]) -> str:
    """Walls and everything not proposed, in mm. Built only from numbers and escaped text."""
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_fmt(size_mm[0])} {_fmt(size_mm[1])}" '
             'fill="none" stroke="currentColor"><style>path{vector-effect:non-scaling-stroke}'
             '.wall{stroke-width:2px}text{fill:currentColor;stroke:none;font-family:sans-serif}</style>']
    size, full = len(parts[0]) + len("</svg>"), False

    def add(part: str) -> None:
        nonlocal size, full
        if size + len(part) > MAX_SVG_CHARS:
            full = True
            return
        size += len(part)
        parts.append(part)

    lines = [s for i, s in enumerate(d.shapes) if i not in skip_shapes]
    lines += [s for i, ins in enumerate(d.inserts) if i not in skip_inserts for s in ins.lines]
    lines.sort(key=lambda s: not on_layer(s.layer, ("WALL",)))       # walls first: they survive the cap
    for s in lines:
        path = " ".join(f"{_fmt(x)} {_fmt(y)}" for x, y in map(at, s.points))
        kind = _kind_of_line(s.layer)
        mark = f' class="{kind}"' if kind else ""
        add(f'<path{mark} d="M{path}{"Z" if s.closed else ""}"/>')
    for t in d.texts:
        if id(t) not in used:
            x, y = at(t.at)
            add(f'<text x="{_fmt(x)}" y="{_fmt(y)}" font-size="{_fmt(round(t.height or 200, 1))}">'
                f'{escape(t.text)}</text>')
    if full:
        warnings.append("the background is too large to draw in full; part of it is left out")
    return "".join(parts) + "</svg>"
