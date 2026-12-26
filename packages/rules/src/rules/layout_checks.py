"""Fixed checks on a line layout (brief 307). Deterministic; every finding names the rule's source.

The rules:

* units are millimetres;
* every footprint is a simple polygon (at least 3 corners, no edges crossing, an area above zero);
* item and link ids are unique, a machine item names a machine, and a machine is drawn once;
* every link joins two different items of the same layout;
* a link's belt (brief 351) is a conveyor item of the same layout, and a conveyor carries at most one link's belt;
* footprints (and link paths and kept belt corners) lie inside the drawing bounds, 0..width by 0..depth;
* no two machines overlap by more than 5% of the smaller one's area.

``blocks_save`` findings mean the drawing is broken and is not stored. The others (bounds, overlap) are normal while a
person is still dragging things around: a draft keeps them, publishing does not. Inputs are read by attribute
(``id``, ``kind``, ``machine_id``, ``footprint``; ``id``, ``from_item``, ``to_item``, ``path``, and ``belt`` with ``item_id`` and ``corners`` where there is one), so any typed object fits.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

SOURCE = "Racklore brief 307, line layout validation rules (tasks/307-layout-model.md)"
BELT_SOURCE = "Racklore brief 351, belts that stay attached (tasks/351-belts-that-stay-attached.md)"
UNITS = "mm"
MAX_OVERLAP_FRACTION = 0.05
MAX_CORNERS = 64
MAX_ITEMS = 1000
MAX_LINKS = 2000
MAX_COORD_MM = 10_000_000.0
MAX_FINDINGS = 50
_EPS = 1e-9

Point = tuple[float, float]


@dataclass(frozen=True)
class LayoutIssue:
    code: str
    message: str
    item_ids: tuple[str, ...] = ()
    blocks_save: bool = True
    source: str = SOURCE


# ---- geometry ---------------------------------------------------------------------------------------------------

def _cross(o: Point, a: Point, b: Point) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def signed_area(poly: Sequence[Point]) -> float:
    """Shoelace area in mm2; positive when the corners run counter-clockwise."""
    return sum(poly[i - 1][0] * p[1] - p[0] * poly[i - 1][1] for i, p in enumerate(poly)) / 2.0


def _on_segment(a: Point, b: Point, p: Point) -> bool:
    return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])


def _segments_touch(a: Point, b: Point, c: Point, d: Point) -> bool:
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if d1 * d2 < 0 and d3 * d4 < 0:
        return True
    return ((d1 == 0 and _on_segment(c, d, a)) or (d2 == 0 and _on_segment(c, d, b))
            or (d3 == 0 and _on_segment(a, b, c)) or (d4 == 0 and _on_segment(a, b, d)))


def _is_simple(poly: Sequence[Point]) -> bool:
    n = len(poly)
    if len(set(poly)) != n:
        return False
    edges = [(poly[i], poly[(i + 1) % n]) for i in range(n)]
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:        # neighbours across the closing corner
                continue
            if _segments_touch(*edges[i], *edges[j]):
                return False
    return True


def _inside_triangle(p: Point, a: Point, b: Point, c: Point) -> bool:
    return _cross(a, b, p) >= 0 and _cross(b, c, p) >= 0 and _cross(c, a, p) >= 0


def triangulate(poly: Sequence[Point]) -> list[tuple[Point, Point, Point]]:
    """Ear clipping for a simple polygon; triangles are counter-clockwise."""
    pts = list(poly) if signed_area(poly) > 0 else list(reversed(poly))
    out: list[tuple[Point, Point, Point]] = []
    while len(pts) > 3:
        n = len(pts)
        for i in range(n):
            a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
            turn = _cross(a, b, c)
            if turn == 0:                    # straight corner: drop it, the shape is unchanged
                pts.pop(i)
                break
            if turn > 0 and not any(_inside_triangle(p, a, b, c) for p in pts if p not in (a, b, c)):
                out.append((a, b, c))
                pts.pop(i)
                break
        else:                                # only reachable through rounding on a degenerate shape
            break
    if len(pts) == 3 and _cross(*pts) > 0:
        out.append((pts[0], pts[1], pts[2]))
    return out


def _clip(subject: Sequence[Point], clip: Sequence[Point]) -> list[Point]:
    """Sutherland-Hodgman: ``subject`` cut to the convex, counter-clockwise ``clip``."""
    out = list(subject)
    for k in range(len(clip)):
        a, b = clip[k - 1], clip[k]
        inp, out = out, []
        for i, q in enumerate(inp):
            p = inp[i - 1]
            sp, sq = _cross(a, b, p), _cross(a, b, q)
            if (sp >= 0) != (sq >= 0):
                t = sp / (sp - sq)
                out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
            if sq >= 0:
                out.append(q)
        if not out:
            break
    return out


def _bbox(poly: Sequence[Point]) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _apart(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def overlap_area(a: Sequence[Point], b: Sequence[Point]) -> float:
    """Area shared by two simple polygons, mm2."""
    if _apart(_bbox(a), _bbox(b)):
        return 0.0
    total = 0.0
    tb = [(t, _bbox(t)) for t in triangulate(b)]
    for ta in triangulate(a):
        box = _bbox(ta)
        for t, other in tb:
            if not _apart(box, other):
                cut = _clip(ta, t)
                if len(cut) >= 3:
                    total += abs(signed_area(cut))
    return total


# ---- checks -----------------------------------------------------------------------------------------------------

def _points(raw: Any) -> list[Point] | None:
    """The corners as floats, or None when anything is not a finite [x, y] within range."""
    try:
        pts = [(float(x), float(y)) for x, y in raw]
    except (TypeError, ValueError):
        return None
    if any(not (math.isfinite(v) and abs(v) <= MAX_COORD_MM) for p in pts for v in p):
        return None
    return pts


def _name(item: Any) -> str:
    return getattr(item, "label", "") or f"{item.kind} {str(item.id)[:8]}"


def check_layout(*, units: str, width_mm: float, depth_mm: float,
                 items: Sequence[Any], links: Sequence[Any]) -> list[LayoutIssue]:
    """Every finding, at most ``MAX_FINDINGS``. Overlaps are measured only once the drawing itself is sound."""
    out: list[LayoutIssue] = []

    def add(code: str, message: str, *ids: Any, blocks_save: bool = True, source: str = SOURCE) -> None:
        if len(out) < MAX_FINDINGS:
            out.append(LayoutIssue(code, message, tuple(str(i) for i in ids), blocks_save, source))

    if units != UNITS:
        add("units", f"units must be {UNITS}, not {units!r}")
    if not all(math.isfinite(v) and 0 < v <= MAX_COORD_MM for v in (width_mm, depth_mm)):
        add("bounds_size", "the drawing needs a width and a depth above 0 mm")
        return out
    if len(items) > MAX_ITEMS or len(links) > MAX_LINKS:
        add("too_large", f"at most {MAX_ITEMS} items and {MAX_LINKS} links")
        return out

    def inside(pts: Iterable[Point]) -> bool:
        return all(-_EPS <= x <= width_mm + _EPS and -_EPS <= y <= depth_mm + _EPS for x, y in pts)

    ids: set[str] = set()
    drawn: set[str] = set()
    machines: list[tuple[Any, list[Point], float]] = []
    for it in items:
        if str(it.id) in ids:
            add("duplicate_id", f"two items share the id {it.id}", it.id)
        ids.add(str(it.id))
        if it.kind == "machine":
            if it.machine_id is None:
                add("machine_missing", f"{_name(it)} is a machine item without a machine", it.id)
            elif str(it.machine_id) in drawn:
                add("machine_twice", f"{_name(it)} draws a machine that is already on the layout", it.id)
            else:
                drawn.add(str(it.machine_id))
        pts = _points(it.footprint)
        if pts is None or not 3 <= len(pts) <= MAX_CORNERS:
            add("footprint", f"{_name(it)} needs 3 to {MAX_CORNERS} corners, each [x, y] in mm", it.id)
            continue
        area = abs(signed_area(pts))
        if area <= _EPS or not _is_simple(pts):
            add("footprint", f"{_name(it)} has a footprint with no area or with edges that cross", it.id)
            continue
        if not inside(pts):
            add("out_of_bounds", f"{_name(it)} reaches outside the drawing", it.id, blocks_save=False)
        if it.kind == "machine":
            machines.append((it, pts, area))

    conveyors = {str(i.id) for i in items if i.kind == "conveyor"}
    carried: set[str] = set()
    link_ids: set[str] = set()
    for ln in links:
        if str(ln.id) in link_ids:
            add("duplicate_id", f"two links share the id {ln.id}", ln.id)
        link_ids.add(str(ln.id))
        ends = str(ln.from_item), str(ln.to_item)
        if ends[0] == ends[1] or not set(ends) <= ids:
            add("link_ends", "a link must join two different items on this layout", ln.id)
        path = _points(ln.path)
        if path is None:
            add("path", "a link path is a list of [x, y] points in mm", ln.id)
        elif not inside(path):
            add("out_of_bounds", "a link path reaches outside the drawing", ln.id, blocks_save=False)
        belt = getattr(ln, "belt", None)
        if belt is None:
            continue
        on = str(belt.item_id)
        if on not in conveyors or on in carried:
            add("belt_item", "a belt is a conveyor on this layout, and carries one link", ln.id, source=BELT_SOURCE)
        carried.add(on)
        corners = _points(belt.corners)
        if corners is None:
            add("path", "a belt corner is an [x, y] point in mm", ln.id, source=BELT_SOURCE)
        elif not inside(corners):
            add("out_of_bounds", "a kept belt corner is outside the drawing", ln.id, blocks_save=False,
                source=BELT_SOURCE)

    if any(i.blocks_save for i in out):
        return out
    for i, (a, pa, area_a) in enumerate(machines):
        for b, pb, area_b in machines[i + 1:]:
            if len(out) >= MAX_FINDINGS:
                return out
            share = overlap_area(pa, pb) / min(area_a, area_b)
            if share > MAX_OVERLAP_FRACTION + _EPS:
                add("overlap", f"{_name(a)} and {_name(b)} overlap by {share:.0%} of the smaller one "
                               f"(at most {MAX_OVERLAP_FRACTION:.0%})", a.id, b.id, blocks_save=False)
    return out


__all__ = ["LayoutIssue", "MAX_CORNERS", "MAX_ITEMS", "MAX_LINKS", "MAX_OVERLAP_FRACTION", "SOURCE", "UNITS",
           "check_layout", "overlap_area", "signed_area", "triangulate"]
