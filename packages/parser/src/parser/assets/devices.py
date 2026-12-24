"""Which rows of an asset register are a PLC or a drive (brief 329), by fixed words.

A maintenance system lists a machine's controller and drives as assets of their own. They belong to a machine. This
only proposes: a person says which machine each one is part of, or that it is a machine after all.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

from .model import AssetRow

_DEVICE = re.compile(r"\b(plc|vfd|vsd|variable (frequency|speed) drive|servo drive|ac drive)\b", re.IGNORECASE)


@dataclass(frozen=True)
class DeviceRow:
    row: int
    external_id: str
    name: str
    location: Optional[str]
    model: Optional[str]
    suggested_parent: Optional[str]     # asset id of a machine row in the same file, when the file says which


def _is_device(a: AssetRow) -> bool:
    return bool(_DEVICE.search(a.description or ""))


def _group(external_id: str) -> str:
    """The asset number without its last segment: "JL3-FIL-PLC" -> "JL3-FIL"."""
    head, sep, _ = external_id.rpartition("-")
    return head if sep else ""


def device_rows(assets: Sequence[AssetRow]) -> list[DeviceRow]:
    machines = [a for a in assets if not _is_device(a)]
    ids = {a.external_id for a in machines}
    out: list[DeviceRow] = []
    for a in assets:
        if not _is_device(a):
            continue
        parent = a.parent if a.parent in ids else None
        group = _group(a.external_id)
        if parent is None and "-" in group:     # a single segment ("JL3") is the whole line, not one machine
            same = [m.external_id for m in machines if _group(m.external_id) == group]
            parent = same[0] if len(same) == 1 else None
        out.append(DeviceRow(row=a.source_row, external_id=a.external_id, name=a.description or a.external_id,
                             location=a.location, model=a.model_raw, suggested_parent=parent))
    return out
