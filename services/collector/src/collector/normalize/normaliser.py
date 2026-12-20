"""Streaming normaliser: drift, late and duplicate readings, scale and range, counter steps (brief 292).

Per reading, in this order:
1. Drift. The median of (device time - collector time) over the last ``DRIFT_WINDOW`` prompt readings of the address; at
   ``DRIFT_MIN_S`` or more the stamp is moved by that much. (Readings older than ``BUFFERED_S`` were buffered: ignored.)
2. Late and duplicate. A reading at or before the newest time kept for the address is dropped: the same time and value is a
   ``duplicate``, an older time is ``late``. A counter is cumulative, so the next reading carries what a dropped late one
   would have added; nothing is lost. Dropping twice gives the same result as once.
3. Scale and range. ``value * scale + offset``; outside ``[min, max]`` the reading is ``suspect`` and carries no value.
4. Counter steps. Rollover (near the maximum, then near zero), reset (down to 10 % or less), backwards (anything else lower:
   delta 0, the baseline stays, so one stale low reading adds nothing; a counter that rises again from the lower value is re-based) and an implausible jump (above twice the top speed for the elapsed time): the delta is never negative.
Every correction increments a counter named by its reason, for the health report.
"""
from __future__ import annotations

import math
import statistics
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Deque, Optional

DRIFT_MIN_S = 30.0
DRIFT_WINDOW = 15
BUFFERED_S = 600.0
RESET_FRACTION = 0.1
ROLLOVER_NEAR = 0.9
INFERRED_MAXIMA = (65_535, 2**31 - 1, 2**32 - 1)
JUMP_FACTOR = 2.0
JUMP_SLACK = 10.0


@dataclass(frozen=True)
class TagNorm:
    address: str
    unit: str = ""
    scale: float = 1.0
    offset: float = 0.0
    physical_min: Optional[float] = None
    physical_max: Optional[float] = None
    counter: bool = False
    bits: Optional[int] = None
    counter_max: Optional[float] = None
    max_per_second: Optional[float] = None
    shift_boundaries: tuple[datetime, ...] = ()
    boundary_tolerance_s: float = 120.0


@dataclass(frozen=True)
class Normalised:
    address: str
    ts: datetime                                 # drift-corrected
    value: Any                                   # engineering units; None when bad or suspect
    status: str                                  # ok | bad | suspect
    delta: Optional[float] = None                # counters only, never negative
    kind: Optional[str] = None                   # normal | rollover | reset | backwards | jump
    reason: Optional[str] = None


@dataclass
class _State:
    drifts: Deque[float] = field(default_factory=lambda: deque(maxlen=DRIFT_WINDOW))
    newest: Optional[datetime] = None
    newest_value: Any = None
    prev: Optional[float] = None
    prev_ts: Optional[datetime] = None
    low: Optional[float] = None                  # lowest value since a backwards step while under the baseline


class Normaliser:
    def __init__(self, tags: dict[str, TagNorm]) -> None:
        self.tags = tags
        self._st: dict[str, _State] = {a: _State() for a in tags}
        self.fired: Counter[str] = Counter()          # reason -> count, bounded by tags x reasons

    def snapshot(self) -> dict[str, int]:
        return dict(self.fired)

    def feed(self, address: str, ts: datetime, value: Any, received_at: Optional[datetime] = None) -> Optional[Normalised]:
        """The normalised reading, or None when it is dropped (late or a duplicate)."""
        tag = self.tags.get(address)
        if tag is None:
            return Normalised(address, ts, value, "ok")
        st = self._st[address]
        if received_at is not None and (received_at - ts).total_seconds() <= BUFFERED_S:
            st.drifts.append((ts - received_at).total_seconds())
        drift = statistics.median(st.drifts) if st.drifts else 0.0
        if abs(drift) >= DRIFT_MIN_S:
            ts = ts - timedelta(seconds=round(drift))
            self.fired["clock_drift_corrected"] += 1
        if st.newest is not None and ts <= st.newest:
            if ts == st.newest and value == st.newest_value:
                self.fired["duplicate_dropped"] += 1
            else:
                self.fired["out_of_order"] += 1
            return None
        st.newest, st.newest_value = ts, value
        if value is None or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return Normalised(address, ts, None, "bad")
        v = float(value) * tag.scale + tag.offset
        if (tag.physical_min is not None and v < tag.physical_min) or (tag.physical_max is not None and v > tag.physical_max):
            self.fired["value_suspect"] += 1
            return Normalised(address, ts, None, "suspect", reason="out_of_range")
        if not tag.counter:
            return Normalised(address, ts, v, "ok")
        return self._counter(tag, st, ts, v)

    def _counter(self, tag: TagNorm, st: _State, ts: datetime, cur: float) -> Normalised:
        prev, prev_ts = st.prev, st.prev_ts
        if prev is None or prev_ts is None:
            st.prev, st.prev_ts = cur, ts
            return Normalised(tag.address, ts, cur, "ok", delta=0.0, kind="normal")
        reason: Optional[str] = None
        if cur >= prev:
            kind, delta = "normal", cur - prev
        else:
            m = self._maximum(tag, prev)
            if m is not None and prev >= ROLLOVER_NEAR * m and cur <= (1 - ROLLOVER_NEAR) * m:
                kind, delta, reason = "rollover", (m + 1 - prev) + cur, "rollover"
            elif cur <= RESET_FRACTION * prev:
                near = any(abs((ts - b).total_seconds()) <= tag.boundary_tolerance_s for b in tag.shift_boundaries)
                kind, delta, reason = "reset", cur, "shift_reset" if near else "restart"
            elif st.low is not None and cur >= st.low:          # set back for good: re-base, count what it rose since
                kind, delta, reason = "backwards", cur - st.low, "rebased"
                st.prev, st.prev_ts, st.low = cur, ts, None
                self.fired["counter_backwards"] += 1
                return Normalised(tag.address, ts, cur, "ok", delta=float(delta), kind=kind, reason=reason)
            else:                                               # a stale low reading: the baseline stays, nothing is counted
                st.low = cur
                self.fired["counter_backwards"] += 1
                return Normalised(tag.address, ts, cur, "ok", delta=0.0, kind="backwards", reason="backwards")
        elapsed = max((ts - prev_ts).total_seconds(), 0.0)
        if tag.max_per_second is not None and kind != "backwards" and delta > JUMP_FACTOR * tag.max_per_second * elapsed + JUMP_SLACK:
            kind, delta, reason = "jump", 0.0, "jump"
        st.prev, st.prev_ts, st.low = cur, ts, None
        if reason:
            self.fired[f"counter_{reason}"] += 1
        return Normalised(tag.address, ts, cur, "ok", delta=float(delta), kind=kind, reason=reason)

    @staticmethod
    def _maximum(tag: TagNorm, prev: float) -> Optional[float]:
        if tag.counter_max:
            return tag.counter_max
        if tag.bits:
            return float(2**tag.bits - 1)
        return next((float(m) for m in INFERRED_MAXIMA if prev <= m), None)
