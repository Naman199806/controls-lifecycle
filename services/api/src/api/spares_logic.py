"""Spares per line (brief 198): the pure rules. No I/O, no clock, no LLM.

* ``available``      on hand minus what open reservations hold.
* ``reorder``        low stock and the quantity that brings availability back to max (to min when max is unset).
* ``line_coverage``  "critical spares covered: 18 of 24" and the gaps, riskiest first.

Ranking of a gap is a plain tuple sort, never a score made up here: machine criticality (highest of the machines
using the part), lifecycle (the confirmed record's status, with its source), then lead time. A part is covered
when the plant holds at least ``max(1, min)`` available. This never says a part is compatible or safe to install.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional, Sequence

LIFECYCLE_RANK = {"active": 0, "unknown": 1, "active_mature": 2, "end_of_life": 3, "discontinued": 4}
CRITICALITY_A = 4  # machine criticality 4 or 5 of 5 counts as an "A" machine in the gap reasons

Key = tuple[str, str]  # (normalised catalog number, series or "")


def part_key(catalog_number: str, series: Optional[str]) -> Key:
    return (catalog_number, series or "")


def available(on_hand: int, reserved: int) -> int:
    return max(0, on_hand - reserved)


def is_low(on_hand: int, reserved: int, min_qty: int) -> bool:
    """Below minimum once reservations are taken out. A minimum of 0 means no minimum is set."""
    return min_qty > 0 and available(on_hand, reserved) < min_qty


def reorder_qty(on_hand: int, reserved: int, min_qty: int, max_qty: Optional[int]) -> int:
    """How many to buy to reach max (min when max is unset). 0 when the part is not low."""
    if not is_low(on_hand, reserved, min_qty):
        return 0
    target = max_qty if max_qty is not None and max_qty >= min_qty else min_qty
    return max(0, target - available(on_hand, reserved))


@dataclass(frozen=True)
class LinePart:
    """One critical BOM entry on a machine of the line."""
    key: Key
    catalog_number: str
    vendor: str
    machine_id: str
    machine_name: str
    qty_installed: int
    criticality: Optional[int]
    lifecycle_status: str = "unknown"
    lifecycle_source_url: Optional[str] = None


@dataclass(frozen=True)
class StockLevel:
    on_hand: int
    reserved: int = 0
    min_qty: int = 0
    lead_time_days: Optional[int] = None
    bin: Optional[str] = None


@dataclass
class Gap:
    catalog_number: str
    key: Key
    vendor: str
    machines: list[str]
    installed: int
    have: int
    needed: int
    criticality: Optional[int]
    lifecycle_status: str
    lead_time_days: Optional[int]
    reasons: list[str] = field(default_factory=list)


@dataclass
class Coverage:
    covered: int
    total: int
    gaps: list[Gap]


def line_coverage(parts: Iterable[LinePart], stock: Mapping[Key, StockLevel]) -> Coverage:
    grouped: dict[Key, list[LinePart]] = {}
    for p in parts:
        grouped.setdefault(p.key, []).append(p)
    gaps: list[Gap] = []
    for key, group in grouped.items():
        level = stock.get(key)
        have = available(level.on_hand, level.reserved) if level else 0
        needed = max(1, level.min_qty if level else 0)
        if have >= needed:
            continue
        crits = [g.criticality for g in group if g.criticality is not None]
        top = max(crits) if crits else None
        status = max((g.lifecycle_status for g in group), key=lambda s: LIFECYCLE_RANK.get(s, 1))
        src = next((g.lifecycle_source_url for g in group if g.lifecycle_status == status and g.lifecycle_source_url), None)
        lead = level.lead_time_days if level else None
        reasons = [f"{have} available, {needed} needed (source: storeroom stock)" if level
                   else "not in the storeroom (source: storeroom stock)"]
        if top is not None:
            reasons.append(f"machine criticality {top}/5" + (" (A machine)" if top >= CRITICALITY_A else "")
                           + " (source: machine records)")
        if status in ("end_of_life", "discontinued"):
            reasons.append(f"lifecycle {status.replace('_', ' ')} (source: {src or 'lifecycle record'})")
        if lead is not None:
            reasons.append(f"lead time {lead} days (source: storeroom stock)")
        gaps.append(Gap(
            catalog_number=group[0].catalog_number, key=key, vendor=group[0].vendor,
            machines=sorted({g.machine_name for g in group}), installed=sum(g.qty_installed for g in group),
            have=have, needed=needed, criticality=top, lifecycle_status=status, lead_time_days=lead, reasons=reasons))
    gaps.sort(key=lambda g: (-(g.criticality or 0), -LIFECYCLE_RANK.get(g.lifecycle_status, 1),
                             -(g.lead_time_days if g.lead_time_days is not None else -1), g.catalog_number))
    return Coverage(covered=len(grouped) - len(gaps), total=len(grouped), gaps=gaps)


def reserve_check(on_hand: int, reserved: int, qty: int) -> Optional[str]:
    """None when ``qty`` can be reserved, otherwise the reason it cannot."""
    if qty < 1:
        return "quantity must be at least 1"
    avail = available(on_hand, reserved)
    if qty > avail:
        return f"only {avail} available ({on_hand} on hand, {reserved} reserved)"
    return None


def csv_cell(value: object) -> str:
    """A CSV cell with spreadsheet formulas neutralised."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def reorder_csv(rows: Sequence[Mapping[str, object]]) -> str:
    import csv
    import io
    cols = ("catalog_number", "vendor", "description", "bin", "on_hand", "reserved", "min", "max", "reorder_qty",
            "unit_cost", "lead_time_days")
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(cols)
    for r in rows:
        w.writerow([csv_cell(r.get(c)) for c in cols])
    return out.getvalue()
