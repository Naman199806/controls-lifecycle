"""Fixed rules: which drawing entities are proposed as layout items, what they are called, and which of the
line's machines each one is. Proposals only: nothing is applied until a person confirms."""
from __future__ import annotations

import dataclasses
import difflib
import math
import re
from typing import Optional, Sequence

from .model import DEFAULT_HEIGHT_MM, MAX_ITEMS
from .reader import Drawing, Point, Text

DEFAULT_MACHINE_LAYERS = ("MACH", "EQUIP", "MACHINE")
CONVEYOR_LAYERS = ("CONV",)
BACKGROUND_LAYERS = ("WALL", "DIM", "ANNO", "GRID", "TITLE", "BORDER", "DEFPOINTS", "COLUMN", "DOOR")
MIN_SIDE_MM = 100.0             # smaller block inserts are symbols, not equipment
NEAR_MM = 1500.0                # a label this close to a shape proposes its name
CONVEYOR_WIDTH_MM = 500.0
FUZZY_MIN = 0.75


@dataclasses.dataclass
class Item:
    layer: str
    block: Optional[str]
    outline: list[Point]
    rotation_deg: float = 0.0
    path: Optional[list[Point]] = None
    conveyor: bool = False
    machine_layer: bool = False
    attribs: list[str] = dataclasses.field(default_factory=list)
    names: list[str] = dataclasses.field(default_factory=list)
    machine_id: Optional[str] = None
    machine_name: Optional[str] = None
    match: Optional[str] = None
    score: float = 0.0
    insert: Optional[int] = None
    shape: Optional[int] = None


def on_layer(layer: str, patterns: Sequence[str]) -> bool:
    return any(p.strip().upper() in layer.upper() for p in patterns if p.strip())


def bbox(points: Sequence[Point]) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _overlap(a: Sequence[Point], b: Sequence[Point]) -> float:
    """Intersection over union of the bounding boxes."""
    ax1, ay1, ax2, ay2 = bbox(a)
    bx1, by1, bx2, by2 = bbox(b)
    inter = max(0.0, min(ax2, bx2) - max(ax1, bx1)) * max(0.0, min(ay2, by2) - max(ay1, by1))
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else 0.0


def _band(path: list[Point], width: float) -> list[Point]:
    """An open polyline as an outline of the given width (mitred joints, capped at twice the width)."""
    pts = [p for i, p in enumerate(path) if not i or math.dist(p, path[i - 1]) > 1e-6]
    if len(pts) < 2:
        return []
    normals = []
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        length = math.dist((x1, y1), (x2, y2))
        normals.append((-(y2 - y1) / length, (x2 - x1) / length))
    left, right = [], []
    for i, (x, y) in enumerate(pts):
        a, b = normals[max(i - 1, 0)], normals[min(i, len(normals) - 1)]
        k = max(1 + a[0] * b[0] + a[1] * b[1], 0.25)
        dx, dy = (a[0] + b[0]) / k * width / 2, (a[1] + b[1]) / k * width / 2
        left.append((x + dx, y + dy))
        right.append((x - dx, y - dy))
    return left + right[::-1]


def propose(d: Drawing, machine_layers: Sequence[str]) -> list[Item]:
    items: list[Item] = []
    for i, ins in enumerate(d.inserts):
        x1, y1, x2, y2 = bbox(ins.corners)
        is_machine = on_layer(ins.layer, machine_layers)
        if not is_machine and (on_layer(ins.layer, BACKGROUND_LAYERS) or min(x2 - x1, y2 - y1) < MIN_SIDE_MM):
            continue
        items.append(Item(ins.layer, ins.name, ins.corners, ins.rotation_deg, machine_layer=is_machine,
                          conveyor=on_layer(ins.layer, CONVEYOR_LAYERS), attribs=ins.attribs, insert=i))
    blocks = [it.outline for it in items]
    for i, s in enumerate(d.shapes):
        if on_layer(s.layer, CONVEYOR_LAYERS):
            outline = s.points if s.closed else _band(s.points, CONVEYOR_WIDTH_MM)
            if outline:
                items.append(Item(s.layer, None, outline, path=None if s.closed else s.points, conveyor=True, shape=i))
        elif s.closed and on_layer(s.layer, machine_layers):
            x1, y1, x2, y2 = bbox(s.points)
            if min(x2 - x1, y2 - y1) >= MIN_SIDE_MM and not any(_overlap(s.points, b) > 0.6 for b in blocks):
                items.append(Item(s.layer, None, s.points, machine_layer=True, shape=i))
    return items[:MAX_ITEMS]


def name_items(items: list[Item], texts: list[Text]) -> set[int]:
    """Give each item its candidate names, best first: block attributes, the label on or near it, the block's
    name. One label names one item. Returns the indexes of the labels used."""
    boxes = [bbox(it.outline) for it in items]
    pairs = []
    for ti, t in enumerate(texts):
        for ii, (x1, y1, x2, y2) in enumerate(boxes):
            gap = math.hypot(max(x1 - t.at[0], 0, t.at[0] - x2), max(y1 - t.at[1], 0, t.at[1] - y2))
            if gap <= NEAR_MM and not items[ii].conveyor:
                pairs.append((gap, math.dist(t.at, ((x1 + x2) / 2, (y1 + y2) / 2)), ti, ii))
    used: set[int] = set()
    near: dict[int, str] = {}
    for _, _, ti, ii in sorted(pairs):
        if ti not in used and ii not in near:
            used.add(ti)
            near[ii] = texts[ti].text
    for ii, it in enumerate(items):
        block = it.block if it.block and not it.block.startswith(("*", "A$")) else None
        it.names = [n for n in (*it.attribs, near.get(ii), block) if n]
    return used


def _normal(name: str) -> str:
    words = re.findall(r"[^\W\d_]+|\d+", name.casefold())
    return "".join(str(int(w)) if w.isdigit() else w for w in words)


def score(candidate: str, machine: str) -> tuple[float, Optional[str]]:
    """exact, then normalised (case, spaces, punctuation, leading zeros), then fuzzy with equal numbers."""
    if candidate == machine:
        return 1.0, "exact"
    a, b = _normal(candidate), _normal(machine)
    if not a or not b:
        return 0.0, None
    if a == b:
        return 0.95, "normalised"
    if re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return 0.0, None
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    return (round(ratio * 0.9, 2), "fuzzy") if ratio >= FUZZY_MIN else (0.0, None)


def match_items(items: list[Item], machines: Sequence[tuple[str, str]]) -> None:
    """Best pairs first; each machine of the line is used at most once."""
    pairs = []
    for ii, it in enumerate(items):
        if it.conveyor:
            continue
        for mi, (_, name) in enumerate(machines):
            for ni, candidate in enumerate(it.names):
                value, how = score(candidate, name)
                if how:
                    pairs.append((-value, ni, ii, mi, how))
    taken_items: set[int] = set()
    taken: set[int] = set()
    for neg, ni, ii, mi, how in sorted(pairs):
        if ii in taken_items or mi in taken:
            continue
        taken_items.add(ii)
        taken.add(mi)
        it = items[ii]
        it.machine_id, it.machine_name, it.match, it.score = machines[mi][0], machines[mi][1], how, -neg
        it.names.insert(0, it.names.pop(ni))        # the name that matched is the one shown


def kind_of(it: Item) -> str:
    return "conveyor" if it.conveyor else "machine" if it.machine_layer or it.machine_id else "item"


def height_of(it: Item) -> float:
    return DEFAULT_HEIGHT_MM.get(kind_of(it), 1000)
