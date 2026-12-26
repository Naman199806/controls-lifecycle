"""Line areas as a filter (brief 346). Fixed rules, no AI.

Membership: a machine belongs to the approved area that lists it. Every other machine of the line, and any row with no
machine, is "not in an area". Areas are offered only on a line of more than 12 machines with an approved area.

Numbers per area come from the same stop and count rows as the line's: each unplanned stop's own seconds inside the
window, and each row's scrap. Nothing is merged across machines, so the areas plus "not in an area" add up to the line.
OEE and throughput are not split: they belong to the whole line's constraint.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Mapping, Optional, Sequence

MIN_MACHINES = 13                    # 12 machines or fewer need no areas (brief 340)
NOT_IN_AN_AREA = "none"
NOT_IN_AN_AREA_NAME = "Not in an area"
SOURCE = ("Unplanned stop seconds and scrap counts from the plant's imported stop and count rows, "
          "by the areas approved for this line.")


@dataclass(frozen=True)
class AreaGroup:
    id: str
    name: str
    machine_ids: tuple[str, ...]


@dataclass(frozen=True)
class LineSplit:
    areas: tuple[AreaGroup, ...]
    unassigned: tuple[str, ...]
    total: int


@dataclass(frozen=True)
class AreaScope:
    """One choice of the filter: an area, or the machines in none."""
    id: str
    name: str
    machine_ids: frozenset[str]
    total: int
    line_ids: frozenset[str] = frozenset()

    def holds(self, machine_id: Any) -> bool:
        """Is a row with this machine (or none) shown under this choice?"""
        if machine_id is None:
            return self.id == NOT_IN_AN_AREA
        mid = str(machine_id)
        if self.id == NOT_IN_AN_AREA:
            return mid in self.machine_ids or mid not in self.line_ids
        return mid in self.machine_ids


def split_line(saved: Sequence[Mapping[str, Any]], machine_ids: Sequence[str]) -> Optional[LineSplit]:
    """The approved areas against today's machines, or None when nothing is offered."""
    on_line = [str(m) for m in machine_ids]
    if len(on_line) < MIN_MACHINES:
        return None
    left = set(on_line)
    areas: list[AreaGroup] = []
    for a in saved:
        mine = tuple(m for m in (str(x) for x in a.get("machine_ids") or []) if m in left)
        if mine:                                       # an area whose machines all left the line drops out
            left.difference_update(mine)
            areas.append(AreaGroup(str(a["id"]), str(a["name"]), mine))
    if not areas:
        return None
    return LineSplit(tuple(areas), tuple(m for m in on_line if m in left), len(on_line))


def area_scope(split: Optional[LineSplit], area: Optional[str]) -> Optional[AreaScope]:
    """The chosen area, or None for the whole line (also when areas are not offered or the id is unknown)."""
    if split is None or not area:
        return None
    every = frozenset(m for a in split.areas for m in a.machine_ids) | frozenset(split.unassigned)
    if area == NOT_IN_AN_AREA:
        return AreaScope(NOT_IN_AN_AREA, NOT_IN_AN_AREA_NAME, frozenset(split.unassigned), split.total, every)
    for a in split.areas:
        if a.id == area:
            return AreaScope(a.id, a.name, frozenset(a.machine_ids), split.total, every)
    return None


@dataclass(frozen=True)
class AreaNumbers:
    area_id: str
    name: str
    machines: int
    stops: int
    downtime_seconds: int
    mttr_minutes: Optional[float]     # downtime / stops
    scrap: int


@dataclass(frozen=True)
class LineAreaNumbers:
    line: AreaNumbers
    areas: tuple[AreaNumbers, ...]    # flow order, "not in an area" last: never ranked


def _sec(t: datetime) -> int:
    return int(t.timestamp())


def _one(area_id: str, name: str, machines: int, stops: int, seconds: int, scrap: int) -> AreaNumbers:
    return AreaNumbers(area_id, name, machines, stops, seconds,
                       round(seconds / 60 / stops, 1) if stops else None, scrap)


def area_numbers(split: LineSplit, stops: Iterable[Any], periods: Iterable[Any], *,
                 start: datetime, end: datetime) -> LineAreaNumbers:
    """Downtime, stops, mean time to repair and scrap of [start, end), per area and for the line."""
    acc: dict[str | None, list[int]] = {}              # machine -> stops, seconds, scrap
    lo, hi = _sec(start), _sec(end)
    for s in stops:
        if s.planned:
            continue
        secs = min(_sec(s.end), hi) - max(_sec(s.start), lo)
        if secs <= 0:
            continue
        row = acc.setdefault(str(s.machine_id), [0, 0, 0])
        row[0] += 1
        row[1] += secs
    for p in periods:
        if start <= p.start < end:                     # a count belongs to the window its start falls in
            acc.setdefault(str(p.machine_id), [0, 0, 0])[2] += p.scrap
    return from_machine_totals(split, acc)


def from_machine_totals(split: LineSplit, totals: Mapping[str | None, Sequence[int]]) -> LineAreaNumbers:
    """The same table from (stops, downtime seconds, scrap) already added up per machine."""
    keys = [a.id for a in split.areas] + [NOT_IN_AN_AREA]
    home = {m: a.id for a in split.areas for m in a.machine_ids}
    acc = {k: [0, 0, 0] for k in keys}
    for machine_id, values in totals.items():
        row = acc[home.get(str(machine_id), NOT_IN_AN_AREA)]
        for i in range(3):
            row[i] += values[i]
    rows = [_one(a.id, a.name, len(a.machine_ids), *acc[a.id]) for a in split.areas]
    rows.append(_one(NOT_IN_AN_AREA, NOT_IN_AN_AREA_NAME, len(split.unassigned), *acc[NOT_IN_AN_AREA]))
    line = _one("", "Whole line", split.total, *(sum(acc[k][i] for k in keys) for i in range(3)))
    return LineAreaNumbers(line, tuple(rows))
