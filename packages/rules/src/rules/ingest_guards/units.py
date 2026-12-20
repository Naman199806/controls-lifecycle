"""Units and scaling (brief 292, rule 3): each mapped tag carries its unit and scale; a value outside its range is suspect.

``engineering = raw * scale + offset``. A scaled value outside ``[physical_min, physical_max]`` (either end may be open)
is held as suspect: it is listed, never used. Runs of suspect readings are logged once, with how many there were.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence

from .models import GuardLog, Reading


@dataclass(frozen=True)
class TagSpec:
    tag: str
    unit: str = ""
    scale: float = 1.0
    offset: float = 0.0
    physical_min: Optional[float] = None
    physical_max: Optional[float] = None

    def scaled(self, raw: float) -> float:
        return raw * self.scale + self.offset

    def outside(self, value: float) -> bool:
        return (self.physical_min is not None and value < self.physical_min) or \
               (self.physical_max is not None and value > self.physical_max)


@dataclass(frozen=True)
class Scaled:
    used: list[Reading]                          # in engineering units, in range
    suspect: list[Reading]                       # in engineering units, out of range: held back


def apply_spec(spec: TagSpec, readings: Sequence[Reading], log: Optional[GuardLog] = None) -> Scaled:
    log = log if log is not None else GuardLog()
    used: list[Reading] = []
    suspect: list[Reading] = []
    run: list[Reading] = []

    def close() -> None:
        if run:
            vals = [r.value for r in run]
            lo, hi = spec.physical_min, spec.physical_max
            log.add("value_suspect", run[0].ts, spec.tag, "out_of_range",
                    f"{len(run)} reading(s) from {min(vals):g} to {max(vals):g} {spec.unit} outside {lo if lo is not None else '-'}..{hi if hi is not None else '-'}: held, not used",
                    severity="problem", amount=float(len(run)))
            run.clear()

    for r in readings:
        v = r.value
        if v is None or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            close()
            used.append(r)                       # a Bad reading or text passes through: the gap guard deals with Bad
            continue
        s = spec.scaled(float(v))
        out = Reading(r.ts, s, r.received_at)
        if spec.outside(s):
            suspect.append(out)
            run.append(out)
        else:
            close()
            used.append(out)
    close()
    return Scaled(used, suspect)
