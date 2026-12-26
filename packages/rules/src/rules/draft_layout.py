"""A draft layout for a line with no floor plan (brief 343): the machines in the order product flows, in rows that turn
back, conveyors between neighbours, sizes from the kind of machine. A fixed rule: the same input gives the same drawing.

The drawing is **not to scale**. Every size is a typical size for the kind of machine, chosen by Racklore and not
measured, and says so. Nothing here may be used for distances, walking routes or anything else that needs scale.

The order is a flat list of :class:`Entry`: ``next`` follows the one before it on the main line, ``beside`` stands side
by side with it, ``branch`` starts (or continues) a side branch off it.
"""
from __future__ import annotations

import math
import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Optional
from uuid import UUID

SOURCE = "Racklore brief 343, draft layout rule (tasks/343-no-floor-plan-still-a-map.md)"
NOTE = "Draft: not to scale. Drawn by a fixed rule from the machine order; sizes are typical, not measured."

PLACES = ("next", "beside", "branch")
MAX_DRAFT_MACHINES = 300
MAX_BESIDE = 5                       # besides the first: six machines side by side
MAX_BRANCH = 12

MARGIN_MM = 2000.0                   # around the drawing; the row turns run in it
GAP_MM = 1500.0                      # between columns: room for a conveyor
BESIDE_GAP_MM = 2500.0                 # room to walk between them, and for the name drawn under the upper one
BRANCH_GAP_MM = 1500.0
ROW_GAP_MM = 3000.0
BELT_MM = 500.0
BELT_HEIGHT_MM = 900.0

# width (along the line), depth, height in mm per shape kind of brief 338. Typical sizes chosen by Racklore.
SIZES: dict[str, tuple[int, int, int]] = {
    "filler": (2500, 2500, 2400), "press": (1500, 1500, 2400), "labeller": (2000, 1400, 1800),
    "robot": (3000, 3000, 2500), "cnc": (3000, 2000, 2200), "oven": (6000, 1800, 1800), "tank": (2000, 2000, 3000),
    "conveyor": (3000, 800, 900), "table": (1500, 1000, 900), "gate": (1200, 1200, 1700),
    "case_packer": (3000, 2000, 2000), "palletizer": (3500, 3500, 2800), "wrapper": (2500, 2500, 2500),
    "cabinet": (1200, 600, 2000), "generic": (2000, 1500, 1800), "block": (2000, 1500, 1500),
}
SHAPE_LABELS = {
    "filler": "filler", "press": "capper or press", "labeller": "labeller", "robot": "robot cell", "cnc": "CNC machine",
    "oven": "oven or tunnel", "tank": "tank", "conveyor": "conveyor", "table": "table", "gate": "inspection gate",
    "case_packer": "case packer", "palletizer": "palletizer", "wrapper": "wrapper", "cabinet": "cabinet",
    "generic": "general machine", "block": "plain block",
}

# The same words and types as the 3D view's rule (apps/web/features/machine-models/shape.ts, brief 338).
_BY_NAME = [(re.compile(p, re.ASCII), shape) for p, shape in (
    (r"\b(de)?palleti[sz]", "palletizer"),
    (r"\b(check|inspect|vision|detector|reject|x-?ray|gate|scale)|weigher\b", "gate"),
    (r"\b(wrap|strapp)", "wrapper"),
    (r"\b(label|coder|date cod|printer)", "labeller"),
    (r"\b(case (pack|erect|seal)|cartoner|caser\b|packer)", "case_packer"),
    (r"\bfill", "filler"),
    (r"\b(capp|press\b|presses\b|seamer|crimp)", "press"),
    (r"\brobot", "robot"),
    (r"\b(cnc|lathe|milling|machining)", "cnc"),
    (r"\b(oven|tunnel|furnace|kiln|dryer|cooler|pasteuri[sz])", "oven"),
    (r"\b(tank|mixer|vessel|silo|kettle|reactor|boiler)", "tank"),
    (r"\btable\b", "table"),
    (r"\b(conveyor|infeed|outfeed|accumulat|elevator|transfer)", "conveyor"),
    (r"\b(cabinet|mcc\b|switchgear|panel\b|plc\b|ups\b)", "cabinet"),
)]
_BY_TYPE = {
    "plc_cell": "cabinet", "electrical_distribution": "cabinet", "robot_cell": "robot", "cnc_machine": "cnc",
    "servo_press": "press", "conveyor": "conveyor", "boiler": "tank", "vision_system": "gate",
    "test_measurement": "gate", "packaging": "case_packer",
    **dict.fromkeys(("motion_drive", "compressor", "pump", "hydraulic_unit", "pneumatics", "hvac_chiller",
                     "injection_molding", "ultrasonic_welder", "welding", "powder_coating", "material_handling",
                     "power_tools", "lab_instrument"), "generic"),
}

# Where a kind of station usually stands on a line, first to last. Used only to prefill the order a person then checks.
_PROCESS = [re.compile(p, re.ASCII) for p in (
    r"\b(depalleti[sz]|unscrambl|bulk infeed|loader\b)", r"\b(rinser|washer|cleaner)", r"\b(mixer|tank|kettle|blend)",
    r"\b(fill)", r"\b(capp|seamer|crimp|closer)", r"\b(pasteuri[sz]|oven|cooler|tunnel|dryer)",
    r"\b(check|inspect|vision|detector|reject|x-?ray|scale)|weigher\b", r"\b(label|coder|date cod|printer)",
    r"\b(accumulat)", r"\b(cartoner|case erect)", r"\b(case pack|caser\b|packer)", r"\b(case seal)", r"\b(palleti[sz])",
    r"\b(wrap|strapp)",
)]


class DraftInputError(ValueError):
    """The order cannot be drawn. The message is for the person."""


@dataclass(frozen=True)
class DraftMachine:
    id: UUID
    name: str
    category: str = "other"
    chosen_shape: Optional[str] = None          # a person's choice on the machine's card (brief 338)


@dataclass(frozen=True)
class Entry:
    machine_id: UUID
    place: str = "next"


@dataclass(frozen=True)
class Size:
    shape: str
    width_mm: int
    depth_mm: int
    height_mm: int
    source: str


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


@dataclass(frozen=True)
class Belt:
    """The conveyor that draws a link (brief 351), so it follows the machines when they are moved."""
    item_id: UUID
    width_mm: int
    corners: list


@dataclass(frozen=True)
class Link:
    id: UUID
    from_item: UUID
    to_item: UUID
    kind: str = "product"
    buffer_units: Optional[int] = None
    path: tuple = ()
    belt: Optional[Belt] = None


@dataclass(frozen=True)
class Draft:
    width_mm: float
    depth_mm: float
    items: list[Item]
    links: list[Link]
    sizes: dict[UUID, Size]
    note: str = NOTE


@dataclass(frozen=True)
class Suggestion:
    entries: list[Entry]
    basis: str                                   # stations, links, numbers, names or list
    why: str


# ---- sizes ----------------------------------------------------------------------------------------------------------

def suggest_shape(name: str, category: Optional[str]) -> Optional[str]:
    words = name.lower()
    return next((shape for pattern, shape in _BY_NAME if pattern.search(words)), None) or _BY_TYPE.get(category or "")


def size_for(m: DraftMachine) -> Size:
    if m.chosen_shape in SIZES:
        shape, why = m.chosen_shape, "chosen on the machine's card"
    elif (by_name := suggest_shape(m.name, None)) is not None:
        shape, why = by_name, "from its name"
    elif (by_type := _BY_TYPE.get(m.category)) is not None:
        shape, why = by_type, "from its equipment type"
    else:
        shape, why = "block", "its kind is not known"
    w, d, h = SIZES[shape]
    return Size(shape, w, d, h, f"Typical {SHAPE_LABELS[shape]} size ({why}), not measured")


# ---- the order ------------------------------------------------------------------------------------------------------

def _natural(name: str) -> list:
    return [(1, int(p), "") if p.isdigit() else (0, 0, p) for p in re.split(r"(\d+)", name.lower())]


def _number(name: str) -> Optional[int]:
    found = re.findall(r"\d+", name)
    return int(found[-1]) if found else None


def _twin_key(name: str) -> str:
    """"Filler 1" and "Filler 2", "Capper A" and "Capper B": the same station twice."""
    return re.sub(r"[\s#_-]*(\d+|\b[a-d])$", "", name.strip().lower())


def _walk(ids: list[UUID], links: Sequence[tuple[UUID, UUID, str]]) -> list[Entry]:
    """Product links in flow order; machines fed by the same ones and feeding the same ones stand side by side, a
    machine only a scrap link reaches is a side branch."""
    known = set(ids)
    after: dict[UUID, list[UUID]] = {i: [] for i in ids}
    before: dict[UUID, set[UUID]] = {i: set() for i in ids}
    scrap: dict[UUID, list[UUID]] = {i: [] for i in ids}
    touched: set[UUID] = set()
    for a, b, kind in links:
        if a not in known or b not in known or a == b or kind == "utility":
            continue
        touched |= {a, b}
        if kind == "scrap":
            scrap[a].append(b)
        elif b not in after[a]:
            after[a].append(b)
            before[b].add(a)
    side = {b for targets in scrap.values() for b in targets if not before[b] and not after[b]}
    waiting = {i: len(before[i]) for i in ids}
    order: list[UUID] = []
    ready = [i for i in ids if i in touched and i not in side and not waiting[i]]
    left = [i for i in ids if i in touched and i not in side]
    while left:
        i = ready.pop(0) if ready else left[0]          # a loop starts at its first machine in the list
        if i not in left:
            continue
        left.remove(i)
        order.append(i)
        opened = []
        for to in after[i]:
            waiting[to] -= 1
            if waiting[to] == 0 and to in left:
                opened.append(to)
        ready = opened + ready
    out: list[Entry] = []
    head: Optional[UUID] = None
    group = 0
    for i in order:
        twin = head is not None and group < MAX_BESIDE and before[i] and before[i] == before[head] \
            and set(after[i]) == set(after[head])
        out.append(Entry(i, "beside" if twin else "next"))
        group = group + 1 if twin else 0
        if not twin:
            head = i
    # side branches go right after the machine they leave (and its twins)
    for a in order:
        targets = [b for b in scrap[a] if b in side][:MAX_BRANCH]
        if targets:
            at = next(n for n, e in enumerate(out) if e.machine_id == a) + 1
            while at < len(out) and out[at].place == "beside":
                at += 1
            out[at:at] = [Entry(b, "branch") for b in targets]
            side -= set(targets)
    placed = {e.machine_id for e in out}
    return out + [Entry(i) for i in ids if i not in placed]


def suggest_order(machines: Sequence[DraftMachine], stations: Iterable[UUID] = (),
                  links: Sequence[tuple[UUID, UUID, str]] = ()) -> Suggestion:
    """The best order known, and what it came from. ``stations`` are machine ids in the line setup's station order;
    ``links`` are (from machine, to machine, kind) of a drawing the line already has."""
    ids = [m.id for m in machines]
    known = set(ids)
    on_stations = [i for i in dict.fromkeys(stations) if i in known]
    if len(on_stations) > 1:
        rest = [i for i in ids if i not in set(on_stations)]
        return Suggestion([Entry(i) for i in on_stations + rest], "stations",
                          "The order of the stations in the line setup.")
    if any(a in known and b in known and kind == "product" for a, b, kind in links):
        return Suggestion(_walk(ids, links), "links", "The flow links already drawn for this line.")

    numbered = {m.id: n for m in machines if (n := _number(m.name)) is not None}
    if len(numbered) > 1 and len(set(numbered.values())) == len(numbered) and len(numbered) >= 0.7 * len(machines):
        ordered = sorted(machines, key=lambda m: (m.id not in numbered, numbered.get(m.id, 0), _natural(m.name)))
        return Suggestion([Entry(m.id) for m in ordered], "numbers", "The numbers in the machine names.")

    def rank(m: DraftMachine) -> int:
        words = m.name.lower()
        return next((n for n, p in enumerate(_PROCESS) if p.search(words)), len(_PROCESS))

    if sum(rank(m) < len(_PROCESS) for m in machines) >= max(2, len(machines) / 2):
        ordered = sorted(machines, key=lambda m: (rank(m), _natural(m.name)))
        entries, group = [], 0
        for n, m in enumerate(ordered):
            twin = n > 0 and group < MAX_BESIDE and rank(m) < len(_PROCESS) \
                and _twin_key(m.name) == _twin_key(ordered[n - 1].name)
            group = group + 1 if twin else 0
            entries.append(Entry(m.id, "beside" if twin else "next"))
        return Suggestion(entries, "names", "What the machines are called: the usual order of such stations.")
    return Suggestion([Entry(i) for i in ids], "list",
                      "Nothing says which order these run in. Drag them into the order product flows.")


def machine_links(items, links) -> list[tuple[UUID, UUID, str]]:
    """(from machine, to machine, kind) of a drawing, passing through conveyors and other items in between."""
    by_id = {i.id: i for i in items}
    out: dict[UUID, list] = {}
    for x in links:
        out.setdefault(x.from_item, []).append(x)
    found: list[tuple[UUID, UUID, str]] = []
    for item in items:
        if item.kind != "machine" or item.machine_id is None:
            continue
        seen = {item.id}
        queue = [(x.to_item, x.kind) for x in out.get(item.id, [])]
        while queue:
            to_id, kind = queue.pop(0)
            if to_id in seen:
                continue
            seen.add(to_id)
            to = by_id.get(to_id)
            if to is not None and to.kind == "machine" and to.machine_id is not None:
                found.append((item.machine_id, to.machine_id, kind))
            else:
                queue += [(x.to_item, x.kind if kind == "product" else kind) for x in out.get(to_id, [])]
    return found


# ---- the drawing ----------------------------------------------------------------------------------------------------

@dataclass
class _Step:
    group: list[DraftMachine]                    # side by side
    branch: list[DraftMachine]


def _steps(entries: Sequence[Entry], machines: Sequence[DraftMachine]) -> list[_Step]:
    if not entries:
        raise DraftInputError("put at least one machine in the order")
    if len(entries) > MAX_DRAFT_MACHINES:
        raise DraftInputError(f"a draft holds at most {MAX_DRAFT_MACHINES} machines; draw a longer line in the editor")
    by_id = {m.id: m for m in machines}
    seen: set[UUID] = set()
    steps: list[_Step] = []
    previous = None
    for e in entries:
        if e.place not in PLACES:
            raise DraftInputError(f"unknown place {e.place!r}: use next, beside or branch")
        m = by_id.get(e.machine_id)
        if m is None:
            raise DraftInputError("a machine in the order is not on this line")
        if m.id in seen:
            raise DraftInputError(f"{m.name} is in the order twice")
        seen.add(m.id)
        if e.place != "next" and not steps:
            raise DraftInputError("the first machine starts the line: it cannot be beside or on a branch")
        if e.place == "next":
            steps.append(_Step([m], []))
        elif e.place == "beside":
            if previous == "branch":
                raise DraftInputError(f"{m.name} cannot stand side by side after a side branch; put it before the branch")
            if len(steps[-1].group) > MAX_BESIDE:
                raise DraftInputError(f"at most {MAX_BESIDE + 1} machines side by side")
            steps[-1].group.append(m)
        else:
            if len(steps[-1].branch) >= MAX_BRANCH:
                raise DraftInputError(f"at most {MAX_BRANCH} machines on one side branch")
            steps[-1].branch.append(m)
        previous = e.place
    return steps


def _rect(x: float, y: float, w: float, d: float) -> list[list[float]]:
    return [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]


def _belt(points: Sequence[tuple[float, float]]) -> tuple[list[list[float]], float]:
    """A conveyor along ``points`` and the way a straight one runs (degrees, clockwise seen from above). Outlined the
    way the editor outlines a belt: one side out, the other side back."""
    normals = []
    for a, b in zip(points, points[1:]):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        normals.append((-(b[1] - a[1]) / length, (b[0] - a[0]) / length))

    def side(i: int, s: int) -> list[float]:
        a, b = normals[max(0, i - 1)], normals[min(i, len(normals) - 1)]
        k = s * BELT_MM / 2 / max(0.3, 1 + a[0] * b[0] + a[1] * b[1])
        return [round(points[i][0] + (a[0] + b[0]) * k, 1) + 0.0, round(points[i][1] + (a[1] + b[1]) * k, 1) + 0.0]

    n = range(len(points))
    turn = 0.0
    if len(points) == 2:
        turn = round(math.degrees(math.atan2(points[1][1] - points[0][1], points[1][0] - points[0][0])) % 360, 3) % 360
    return [side(i, -1) for i in n] + [side(i, 1) for i in reversed(n)], turn


def draft_layout(entries: Sequence[Entry], machines: Sequence[DraftMachine],
                 new_id=uuid.uuid4) -> Draft:
    steps = _steps(entries, machines)
    sizes = {m.id: size_for(m) for s in steps for m in s.group + s.branch}
    per_row = min(12, max(3, math.ceil(math.sqrt(2 * len(steps)))))
    column = max(s.width_mm for s in sizes.values())
    pitch = column + GAP_MM
    rows = [steps[n:n + per_row] for n in range(0, len(steps), per_row)]
    across = min(per_row, len(steps))

    def below(step: _Step) -> float:
        """How far a step reaches under its row's centre line."""
        first = sizes[step.group[0].id].depth_mm
        return first / 2 + sum(sizes[m.id].depth_mm + BESIDE_GAP_MM for m in step.group[1:]) \
            + sum(sizes[m.id].depth_mm + BRANCH_GAP_MM for m in step.branch)

    machine_items: list[Item] = []
    belts: list[Item] = []
    links: list[Link] = []
    boxes: dict[UUID, tuple[float, float, float, float]] = {}        # item id -> x, y, width, depth

    def belt(source: Item, target: Item, *points: tuple[float, float]) -> None:
        """Draw the conveyor of the link from ``source`` to ``target`` and attach it to that link."""
        if math.hypot(points[-1][0] - points[0][0], points[-1][1] - points[0][1]) < 100 and len(points) == 2:
            return
        footprint, turn = _belt(points)
        item = Item(new_id(), "conveyor", footprint, label=f"Conveyor {len(belts) + 1}",
                    height_mm=BELT_HEIGHT_MM, rotation_deg=turn, z=1)
        belts.append(item)
        n = next(n for n, x in enumerate(links) if x.from_item == source.id and x.to_item == target.id)
        links[n] = replace(links[n], path=tuple([round(x, 1), round(y, 1)] for x, y in points),
                           belt=Belt(item.id, int(BELT_MM), [[round(x, 1), round(y, 1)] for x, y in points[1:-1]]))

    def put(m: DraftMachine, centre_x: float, top: float) -> Item:
        s = sizes[m.id]
        x = centre_x - s.width_mm / 2
        item = Item(new_id(), "machine", _rect(x, top, s.width_mm, s.depth_mm), m.id, m.name[:120], s.height_mm, 0.0, 2)
        boxes[item.id] = (x, top, s.width_mm, s.depth_mm)
        machine_items.append(item)
        return item

    top = MARGIN_MM
    previous: list[Item] = []
    previous_row = -1
    previous_lane = 0.0
    for r, row in enumerate(rows):
        lane = top + max(sizes[s.group[0].id].depth_mm for s in row) / 2
        for c, step in enumerate(row):
            col = c if r % 2 == 0 else per_row - 1 - c
            cx = MARGIN_MM + col * pitch + column / 2
            first = step.group[0]
            group = [put(first, cx, lane - sizes[first.id].depth_mm / 2)]
            under = lane + sizes[first.id].depth_mm / 2
            for m in step.group[1:]:
                group.append(put(m, cx, under + BESIDE_GAP_MM))
                under += BESIDE_GAP_MM + sizes[m.id].depth_mm
            for a in previous:
                for b in group:
                    links.append(Link(new_id(), a.id, b.id))
            if previous and previous_row == r:
                # from the side of each machine that faces the next step
                heading = 1 if r % 2 == 0 else -1
                for a in previous:
                    for b in group:
                        if a is not previous[0] and b is not group[0]:
                            continue
                        ax, ay, aw, ad = boxes[a.id]
                        bx, by, bw, bd = boxes[b.id]
                        belt(a, b, (ax + (aw if heading > 0 else 0), ay + ad / 2), (bx + (0 if heading > 0 else bw), by + bd / 2))
            elif previous and not turning.branch:
                # the row turns back in the same column: straight down
                ax, ay, aw, ad = boxes[previous[-1].id]
                bx, by, bw, bd = boxes[group[0].id]
                belt(previous[-1], group[0], (ax + aw / 2, ay + ad), (bx + bw / 2, by))
            elif previous:
                # a side branch hangs under the turn: out into the margin, down, and in again
                right = previous_row % 2 == 0
                outer = MARGIN_MM + per_row * pitch - GAP_MM + 1000 if right else MARGIN_MM - 1000
                ax, ay, aw, ad = boxes[previous[0].id]
                bx, by, bw, bd = boxes[group[0].id]
                belt(previous[0], group[0], (ax + (aw if right else 0), previous_lane), (outer, previous_lane),
                     (outer, lane), (bx + (bw if right else 0), lane))
            before = group[0]
            for m in step.branch:
                item = put(m, cx, under + BRANCH_GAP_MM)
                links.append(Link(new_id(), before.id, item.id))
                belt(before, item, (cx, under), (cx, under + BRANCH_GAP_MM))
                under += BRANCH_GAP_MM + sizes[m.id].depth_mm
                before = item
            previous, previous_row, previous_lane, turning = group, r, lane, step
        top = lane + max(below(s) for s in row) + ROW_GAP_MM

    width = MARGIN_MM * 2 + (per_row if len(rows) > 1 else across) * pitch - GAP_MM
    depth = top - ROW_GAP_MM + MARGIN_MM
    return Draft(width, depth, machine_items + belts, links, sizes)


__all__ = ["DraftInputError", "DraftMachine", "Draft", "Entry", "Item", "Link", "MAX_BESIDE", "MAX_BRANCH",
           "MAX_DRAFT_MACHINES", "NOTE", "PLACES", "SIZES", "SOURCE", "Size", "Suggestion", "draft_layout", "machine_links",
           "size_for", "suggest_order", "suggest_shape"]
