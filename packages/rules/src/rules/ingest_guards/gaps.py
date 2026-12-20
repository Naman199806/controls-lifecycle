"""Gaps (brief 292, rule 4): missing data is unknown, never stopped and never running.

A gap is the span between two good readings of a heartbeat tag (a counter that is sent on a steady beat) that are further
apart than ``GAP_FACTOR`` x the usual interval (at least ``GAP_MIN_S``), or that have Bad readings between them, or the
tail from the last reading to the end of the window. In the machine states the gap becomes state ``unknown``. For OEE an unknown span
is left out of planned production time with reason ``UNKNOWN_DATA`` (like planned time, so it counts as neither run nor
loss) and is reported on its own, so the figure says how much of the shift it could not see.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence

from ..live_kpi import StateSpan
from .models import GuardLog, Reading

GAP_FACTOR = 3.0
GAP_MIN_S = 120.0
UNKNOWN = "unknown"
UNKNOWN_REASON = "UNKNOWN_DATA"


@dataclass(frozen=True)
class Gap:
    start: datetime
    end: datetime

    @property
    def seconds(self) -> float:
        return (self.end - self.start).total_seconds()


def usual_interval(readings: Sequence[Reading]) -> float:
    ts = [r.ts for r in readings if r.value is not None]
    steps = [(b - a).total_seconds() for a, b in zip(ts, ts[1:]) if b > a]
    return statistics.median(steps) if steps else 60.0


def find_gaps(readings: Sequence[Reading], *, interval_s: Optional[float] = None, window_end: Optional[datetime] = None,
              tag: str = "", log: Optional[GuardLog] = None) -> list[Gap]:
    log = log if log is not None else GuardLog()
    limit = max(GAP_MIN_S, GAP_FACTOR * (interval_s if interval_s else usual_interval(readings)))
    ordered = sorted(readings, key=lambda r: r.ts)
    good = [r.ts for r in ordered if r.value is not None]
    gaps: list[Gap] = []
    last: Optional[datetime] = None
    bad_since = False
    for r in ordered:                                    # Bad readings (no value) mark a gap however short it was
        if r.value is None:
            bad_since = last is not None
            continue
        if last is not None and (bad_since or (r.ts - last).total_seconds() > limit):
            gaps.append(Gap(last, r.ts))
        last, bad_since = r.ts, False
    if good and window_end is not None and (window_end - good[-1]).total_seconds() > limit:
        gaps.append(Gap(good[-1], window_end))
    for g in gaps:
        log.add("gap_unknown", g.start, tag, "no_readings", f"nothing from {g.start:%H:%M:%S}Z to {g.end:%H:%M:%S}Z ({g.seconds / 60:.1f} min): unknown",
                severity="problem", amount=g.seconds)
    return gaps


def in_gap(start: datetime, end: datetime, gaps: Sequence[Gap]) -> bool:
    return any(g.start <= start and end <= g.end for g in gaps)


def spans_with_unknown(spans: Sequence[StateSpan], gaps: Sequence[Gap], window_end: datetime) -> list[StateSpan]:
    """Cut every gap out of the state spans and put an ``unknown`` span there."""
    out: list[StateSpan] = []
    for s in spans:
        s_end = s.end or window_end
        cuts = sorted((max(g.start, s.start), min(g.end, s_end)) for g in gaps if g.start < s_end and g.end > s.start)
        cur = s.start
        for a, b in cuts:
            if a > cur:
                out.append(StateSpan(s.machine_id, s.state, cur, a, s.planned, s.reason_code))
            cur = max(cur, b)
        if cur < s_end:
            out.append(StateSpan(s.machine_id, s.state, cur, s.end if s.end is not None else None, s.planned, s.reason_code))
    machines = {s.machine_id for s in spans}
    for m in sorted(machines):
        out.extend(StateSpan(m, UNKNOWN, g.start, g.end, True, UNKNOWN_REASON) for g in gaps)
    return sorted(out, key=lambda s: (s.machine_id, s.start))


def unknown_minutes(spans: Sequence[StateSpan], machine_id: str) -> float:
    return sum((s.end - s.start).total_seconds() for s in spans if s.machine_id == machine_id and s.state == UNKNOWN and s.end) / 60
