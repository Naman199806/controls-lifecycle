"""Read an untrusted ASCII DXF with ezdxf, within fixed limits. Only the model space is read.

Nothing outside the bytes handed in is opened: external references (XREF) and linked images are skipped. Block
definitions are measured once and cached, and the linework expanded from them has a fixed budget, so nested
blocks cannot blow up. Output is in millimetres, still y-up as drawn.
"""
from __future__ import annotations

import dataclasses
import io
import math
from typing import Optional

from .errors import CadPlanDwg, CadPlanError, CadPlanTooLarge

MAX_BYTES = 20 * 1024 * 1024
MAX_ENTITIES = 200_000          # DXF records, counted before the file is parsed
MAX_BLOCK_POINTS = 100_000      # points expanded out of block definitions, per file
MAX_BLOCK_DEPTH = 8
MAX_COORD_MM = 1e8              # 100 km: anything beyond is a broken drawing
ARC_STEPS = 48                  # segments per full circle

UNIT_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}
_INSUNITS = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m"}

Point = tuple[float, float]


@dataclasses.dataclass(frozen=True)
class Shape:
    layer: str
    points: list[Point]
    closed: bool


@dataclasses.dataclass(frozen=True)
class Insert:
    layer: str
    name: str
    corners: list[Point]        # the block's bounding box, placed (4 corners)
    rotation_deg: float         # counter-clockwise, as drawn
    attribs: list[str]
    lines: list[Shape]          # the block's linework, placed (bounded)


@dataclasses.dataclass(frozen=True)
class Text:
    layer: str
    text: str
    at: Point
    height: float


@dataclasses.dataclass
class Drawing:
    units: str
    units_source: str           # drawing | chosen | assumed
    shapes: list[Shape]
    inserts: list[Insert]
    texts: list[Text]
    layers: dict[str, int]
    warnings: list[str]


def _check(data: bytes) -> None:
    if len(data) > MAX_BYTES:
        raise CadPlanTooLarge(f"drawings above {MAX_BYTES // (1024 * 1024)} MB are not read; export the line's area")
    if data[:4] == b"AC10":
        raise CadPlanDwg("DWG is not read. Export it as ASCII DXF from AutoCAD or DWG TrueView (free)")
    if data.startswith(b"AutoCAD Binary DXF"):
        raise CadPlanError("binary DXF is not read; save it as ASCII DXF")
    if sum(1 for code in data.split(b"\n")[::2] if code.strip() == b"0") > MAX_ENTITIES:
        raise CadPlanTooLarge(f"drawings above {MAX_ENTITIES} entities are not read; export the line's area")


def _load(data: bytes):
    try:
        from ezdxf import recover
    except ImportError:  # pragma: no cover - deployment without the parser's "cad" extra
        raise CadPlanError("DXF reading is not installed on this server (parser extra 'cad')") from None
    try:
        doc, _ = recover.read(io.BytesIO(data))
    except Exception:  # noqa: BLE001 - any reader failure is "not a drawing", without echoing contents
        raise CadPlanError("not a readable ASCII DXF file") from None
    return doc


def _arc(cx: float, cy: float, r: float, start: float, sweep: float) -> list[Point]:
    n = max(2, math.ceil(ARC_STEPS * min(abs(sweep), 2 * math.pi) / (2 * math.pi)))
    return [(cx + r * math.cos(start + sweep * i / n), cy + r * math.sin(start + sweep * i / n)) for i in range(n + 1)]


def _bulged(vertices: list, closed: bool) -> list[Point]:
    """Polyline vertices (x, y, bulge) as straight points; a bulge is tan(arc angle / 4)."""
    if closed and vertices:
        vertices = vertices + [vertices[0]]
    out: list[Point] = []
    for i, (x, y, bulge) in enumerate(vertices):
        if not out:
            out.append((x, y))
        if i + 1 == len(vertices):
            break
        x2, y2 = vertices[i + 1][0], vertices[i + 1][1]
        if not bulge or (x, y) == (x2, y2):
            out.append((x2, y2))
            continue
        off = (1 - bulge * bulge) / (4 * bulge)
        cx, cy = (x + x2) / 2 - off * (y2 - y), (y + y2) / 2 + off * (x2 - x)
        out += _arc(cx, cy, math.hypot(x - cx, y - cy), math.atan2(y - cy, x - cx), 4 * math.atan(bulge))[1:]
    return out


def _outline(e) -> Optional[tuple[list[Point], bool]]:
    """(points in world coordinates, closed) for a line-like entity, else None."""
    kind = e.dxftype()
    verts = None
    if kind == "LINE":
        return [(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)], False
    if kind == "SPLINE":                        # background detail only: the control polygon is close enough
        return [(p[0], p[1]) for p in (list(e.control_points) or list(e.fit_points))], False
    if kind == "LWPOLYLINE":
        closed, verts = e.closed, [(x, y, b) for x, y, b in e.get_points("xyb")]
    elif kind == "POLYLINE" and (e.is_2d_polyline or e.is_3d_polyline):
        closed = e.is_closed
        verts = [(v.dxf.location.x, v.dxf.location.y, v.dxf.get("bulge", 0)) for v in e.vertices]
    elif kind == "CIRCLE":
        closed, pts = True, _arc(e.dxf.center.x, e.dxf.center.y, e.dxf.radius, 0, 2 * math.pi)[:-1]
    elif kind == "ARC":
        sweep = math.radians((e.dxf.end_angle - e.dxf.start_angle) % 360 or 360)
        closed, pts = False, _arc(e.dxf.center.x, e.dxf.center.y, e.dxf.radius, math.radians(e.dxf.start_angle), sweep)
    else:
        return None
    if verts is not None:
        pts = _bulged(verts, closed)
        if len(pts) > 2 and math.dist(pts[0], pts[-1]) < 1e-6:
            pts, closed = pts[:-1], True
    # 2D entities may sit in a mirrored object coordinate system (extrusion 0,0,-1).
    if e.dxf.is_supported("extrusion") and e.dxf.hasattr("extrusion") and e.dxf.extrusion.z < 0:
        pts = [(-x, y) for x, y in pts]
    return pts, closed


def _corners(box: tuple) -> list[Point]:
    x1, y1, x2, y2 = box
    return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


def _place(matrix, points) -> list[Point]:
    return [(v.x, v.y) for v in matrix.transform_vertices((x, y, 0) for x, y in points)]


class _Reader:
    def __init__(self, doc, scale: float):
        self.doc, self.scale = doc, scale
        self.budget = MAX_BLOCK_POINTS
        self.cache: dict[str, tuple[Optional[tuple], list[Shape]]] = {}
        self.warnings: dict[str, int] = {}

    def warn(self, what: str) -> None:
        self.warnings[what] = self.warnings.get(what, 0) + 1

    def take(self, n: int) -> bool:
        if n > self.budget:
            self.budget = 0
            self.warn("some blocks have too much detail; part of their linework is not drawn")
            return False
        self.budget -= n
        return True

    def block(self, name: str, depth: int) -> tuple[Optional[tuple], list[Shape]]:
        """(bbox, linework) of a block definition in its own units; cached, so each is walked once."""
        if name in self.cache:
            return self.cache[name]
        self.cache[name] = (None, [])           # a block that includes itself sees an empty one
        blk = self.doc.blocks.get(name)
        if blk is None or depth > MAX_BLOCK_DEPTH:
            self.warn("a block is missing or nested too deeply; it was skipped")
            return None, []
        if blk.block is not None and blk.block.dxf.get("flags", 0) & (4 | 8):
            self.warn("an external reference was not followed; bind it in CAD to include it")
            return None, []
        box: list[float] = []
        lines: list[Shape] = []

        def grow(points) -> None:
            for x, y in points:
                box[:] = [min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y)] if box else [x, y, x, y]

        for e in blk:
            if e.dxftype() == "INSERT":
                inner, inner_lines = self.block(e.dxf.name, depth + 1)
                if inner is None:
                    continue
                m = e.matrix44()
                grow(_place(m, _corners(inner)))
                for s in inner_lines:
                    if not self.take(len(s.points)):
                        break
                    lines.append(Shape(s.layer, _place(m, s.points), s.closed))
                continue
            got = _outline(e)
            if got and got[0]:
                grow(got[0])
                if self.take(len(got[0])):
                    lines.append(Shape(e.dxf.layer, got[0], got[1]))
        out = (tuple(box) if box else None), lines
        self.cache[name] = out
        return out

    def mm(self, points) -> Optional[list[Point]]:
        out = [(x * self.scale, y * self.scale) for x, y in points]
        if all(math.isfinite(v) and abs(v) <= MAX_COORD_MM for p in out for v in p):
            return out
        self.warn("an entity with impossible coordinates was skipped")
        return None

    def insert(self, e, layer: str) -> Optional[Insert]:
        box, lines = self.block(e.dxf.name, 1)
        if box is None:
            return None
        if e.mcount > 1:
            self.warn("a block array is read as its first block only")
        m = e.matrix44()
        corners = self.mm(_place(m, _corners(box)))
        if corners is None:
            return None
        placed = []
        for s in lines:
            if not self.take(len(s.points)):
                break
            pts = self.mm(_place(m, s.points))
            if pts:
                placed.append(Shape(layer if s.layer == "0" else s.layer, pts, s.closed))
        dx, dy = corners[1][0] - corners[0][0], corners[1][1] - corners[0][1]
        attribs = [a.dxf.text.strip()[:120] for a in e.attribs if a.dxf.text.strip()]
        return Insert(layer, e.dxf.name[:120], corners, math.degrees(math.atan2(dy, dx)) % 360, attribs, placed)


def read_dxf(data: bytes, units: Optional[str] = None) -> Drawing:
    """Read a DXF. ``units`` overrides $INSUNITS; a drawing without units is assumed to be mm and says so."""
    if units is not None and units not in UNIT_MM:
        raise CadPlanError(f"units are one of {', '.join(UNIT_MM)}")
    _check(data)
    doc = _load(data)
    declared = _INSUNITS.get(doc.header.get("$INSUNITS", 0)) if b"$INSUNITS" in data else None
    unit = units or declared or "mm"
    source = "chosen" if units else "drawing" if declared else "assumed"
    r = _Reader(doc, UNIT_MM[unit])
    d = Drawing(unit, source, [], [], [], {}, [])
    hidden = {x.dxf.name.lower() for x in doc.layers if x.is_off() or x.is_frozen()}
    for e in doc.modelspace():
        layer, kind = e.dxf.layer, e.dxftype()
        if layer.lower() in hidden:
            r.warn("entities on layers that are off or frozen were skipped")
            continue
        d.layers[layer] = d.layers.get(layer, 0) + 1
        try:
            if kind == "INSERT":
                got_insert = r.insert(e, layer)
                if got_insert:
                    d.inserts.append(got_insert)
            elif kind in ("TEXT", "MTEXT"):
                text = " ".join(e.plain_text().split())[:120]
                at = r.mm([(e.dxf.insert.x, e.dxf.insert.y)])
                if text and at:
                    height = e.dxf.get("char_height" if kind == "MTEXT" else "height", 0) or 0
                    d.texts.append(Text(layer, text, at[0], abs(height) * r.scale))
            else:
                got = _outline(e)
                if got is None:
                    r.warn(f"{kind} entities are not drawn")
                    continue
                pts = r.mm(got[0])
                if pts and len(pts) > 1:
                    d.shapes.append(Shape(layer, pts, got[1] and len(pts) > 2))
        except Exception:  # noqa: BLE001 - one damaged entity must not sink the drawing
            r.warn("a damaged entity was skipped")
    d.warnings = [w if n == 1 else f"{w} ({n}x)" for w, n in r.warnings.items()]
    return d
