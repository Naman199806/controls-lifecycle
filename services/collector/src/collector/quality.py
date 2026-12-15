"""Edge half of the data-quality monitor (brief 214): what the collector keeps of a reading that is not clean.

The server decides what is wrong with a signal (``rules.data_quality``). It can only see what arrives, so this module
makes sure the evidence arrives:

* A Bad or Uncertain reading is sent as the same address and time with NO value (``None``). The server then shows
  "bad quality since 14:02" instead of silence it cannot tell from a dead link. It is never sent as a number.
* A value that is not finite (NaN, infinity) cannot be carried in JSON, so it is dropped here and counted.
* A reading stamped more than ``CLOCK_LIMIT_S`` in the future is still sent (the server flags it); it is counted so
  the health report can say the PLC clock is off.

Pure and read-only: nothing here touches a plant system. Wiring it into the connection loop is a one-line change in
``collector.mapping.runner.on_value`` (see the brief's integration notes).
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Optional

from collector.sources.base import Value

CLOCK_LIMIT_S = 120.0


class QualityTally:
    """Counts of what was not clean, for the health report. Bounded by the number of mapped addresses."""

    def __init__(self) -> None:
        self.bad: Counter[str] = Counter()
        self.not_finite: Counter[str] = Counter()
        self.future: Counter[str] = Counter()

    def snapshot(self) -> dict[str, dict[str, int]]:
        return {"bad": dict(self.bad), "not_finite": dict(self.not_finite), "future": dict(self.future)}

    @property
    def total(self) -> int:
        return sum(self.bad.values()) + sum(self.not_finite.values()) + sum(self.future.values())


def for_upload(v: Value, *, tally: Optional[QualityTally] = None, now: Optional[datetime] = None) -> Optional[Value]:
    """The value to buffer for the API, or None to drop it."""
    if tally is not None:
        ref = now or datetime.now(timezone.utc)
        if v.ts - ref > timedelta(seconds=CLOCK_LIMIT_S):
            tally.future[v.address] += 1
    if not v.good:
        if tally is not None:
            tally.bad[v.address] += 1
        return replace(v, value=None, good=True)
    if isinstance(v.value, float) and not math.isfinite(v.value):
        if tally is not None:
            tally.not_finite[v.address] += 1
        return None
    return v


__all__ = ["CLOCK_LIMIT_S", "QualityTally", "for_upload"]
