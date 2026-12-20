"""Counters (brief 292, rule 1): rollover, reset and backwards jumps told apart by fixed rules.

For each reading after the first, with ``prev`` the last good value and ``cur`` this one:

  cur >= prev                         normal: delta = cur - prev
  prev near a maximum, cur near zero  rollover: delta = (max + 1 - prev) + cur. The maximum is the declared one, else
                                      2^bits - 1 for a declared width, else the smallest of 65 535 / 2^31 - 1 / 2^32 - 1
                                      that is at least ``prev`` (near = 90 % / 10 %)
  cur <= 10 % of prev                 reset: delta = cur (what it counted since). Reason ``shift_reset`` when the time is
                                      within ``boundary_tolerance_s`` of a shift change, else ``restart``
  anything else lower                 backwards: delta = 0, a problem to check the tag. The old value stays the baseline, so a
                                      single stale low reading adds nothing and the next good one is counted from the baseline.
                                      If the counter then rises again from the lower value while still under the baseline, it
                                      really was set back: it is re-based there and counts only what it rose since

Then, when ``max_per_second`` is known, a delta above ``JUMP_FACTOR`` x top speed x elapsed time (plus ``JUMP_SLACK``)
is held back (delta 0, ``counter_jump``). So no step is ever negative or larger than the line can make. Every
correction is written to the log with its reason. Pure arithmetic: no clock, no I/O, no plant writes.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Optional, Sequence

from .models import GuardLog, Reading

RESET_FRACTION = 0.1
ROLLOVER_NEAR = 0.9
INFERRED_MAXIMA = (65_535, 2**31 - 1, 2**32 - 1)
JUMP_FACTOR = 2.0
JUMP_SLACK = 10.0
Kind = Literal["normal", "rollover", "reset", "backwards", "jump"]


@dataclass(frozen=True)
class CounterRule:
    bits: Optional[int] = None                   # a declared register width (16, 32)
    counter_max: Optional[float] = None          # a declared maximum, wins over bits
    max_per_second: Optional[float] = None       # the line's top speed in counted units a second
    shift_boundaries: Sequence[datetime] = ()
    boundary_tolerance_s: float = 120.0

    def maximum(self, prev: float) -> Optional[float]:
        if self.counter_max:
            return self.counter_max
        if self.bits:
            return float(2**self.bits - 1)
        return next((float(m) for m in INFERRED_MAXIMA if prev <= m), None)


@dataclass(frozen=True)
class CounterStep:
    start: datetime                              # the previous good reading
    ts: datetime
    delta: float                                 # never negative
    kind: Kind
    raw_before: float
    raw_after: float


def _num(v) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def normalise_counter(readings: Sequence[Reading], rule: CounterRule = CounterRule(), *, tag: str = "",
                      log: Optional[GuardLog] = None) -> list[CounterStep]:
    log = log if log is not None else GuardLog()
    steps: list[CounterStep] = []
    prev: Optional[float] = None
    prev_ts: Optional[datetime] = None
    low: Optional[float] = None                  # the lowest value seen since a backwards step, while under the baseline
    for r in readings:
        cur = _num(r.value)
        if cur is None:
            continue
        if prev is None or prev_ts is None:
            prev, prev_ts = cur, r.ts
            continue
        kind: Kind
        if cur >= prev:
            kind, delta = "normal", cur - prev
        else:
            m = rule.maximum(prev)
            if m is not None and prev >= ROLLOVER_NEAR * m and cur <= (1 - ROLLOVER_NEAR) * m:
                kind, delta = "rollover", (m + 1 - prev) + cur
                log.add("counter_rollover", r.ts, tag, f"{int(m + 1).bit_length() - 1}_bit" if not rule.counter_max else "declared_max",
                        f"went from {prev:g} to {cur:g}: wrapped past {m:g}, {delta:g} counted", amount=delta)
            elif cur <= RESET_FRACTION * prev:
                kind, delta = "reset", cur
                near = any(abs((r.ts - b).total_seconds()) <= rule.boundary_tolerance_s for b in rule.shift_boundaries)
                reason = "shift_reset" if near else "restart"
                log.add("counter_reset", r.ts, tag, reason,
                        f"went from {prev:g} to {cur:g}: {'shift reset' if near else 'PLC restart or reset'}, {delta:g} counted", amount=delta)
            elif low is not None and cur >= low:
                kind, delta = "backwards", cur - low
                log.add("counter_backwards", r.ts, tag, "rebased",
                        f"stayed under {prev:g} and rose again from {low:g} to {cur:g}: counter was set back, re-based, {delta:g} counted",
                        severity="problem", amount=prev - cur)
                steps.append(CounterStep(steps[-1].ts, r.ts, float(delta), kind, low, cur))
                prev, prev_ts, low = cur, r.ts, None
                continue
            else:
                kind, delta = "backwards", 0.0
                low = cur
                log.add("counter_backwards", r.ts, tag, "not_reset_or_rollover",
                        f"went back from {prev:g} to {cur:g}: not counted, check the tag", severity="problem", amount=prev - cur)
                steps.append(CounterStep(prev_ts, r.ts, 0.0, kind, prev, cur))
                continue
        elapsed = max((r.ts - prev_ts).total_seconds(), 0.0)
        if rule.max_per_second is not None and kind != "backwards" and delta > JUMP_FACTOR * rule.max_per_second * elapsed + JUMP_SLACK:
            log.add("counter_jump", r.ts, tag, "above_top_speed",
                    f"rose by {delta:g} in {elapsed:g} s, more than the line can make: not counted", severity="problem", amount=delta)
            kind, delta = "jump", 0.0
        steps.append(CounterStep(prev_ts, r.ts, float(delta), kind, prev, cur))
        prev, prev_ts, low = cur, r.ts, None
    return steps
