"""Time (brief 292, rule 2): clock drift, out-of-order and duplicate readings, local times and shift calendars.

Drift: the median of (device time - collector time) over readings that arrived promptly (within ``BUFFERED_S``;
older ones were buffered through an outage). At ``DRIFT_MIN_S`` or more, every stamp moves by that much. The collector's
clock is the reference; the collector's own drift against ours is the existing ``clock_drift`` finding (214).

Order and duplicates: readings are put in source-time order; a reading with the same time and value as one kept is
dropped. Same time but a different value keeps the first one that arrived. Both steps are idempotent: running them on
their own output, or on the input twice over, gives the same list.

Local times: a stamp with no zone (a CSV in plant wall-clock time) is converted with the plant's zone. The hour that
repeats in autumn is read as first pass then second pass when the series would otherwise go back; the hour that does not
exist in spring is moved forward. Both are logged.

Shift calendars: shifts are local wall-clock times, so a 22:00-06:00 shift is 7 h on the spring night and 9 h on the
autumn night, and it crosses midnight. ``ShiftCalendar.window_for`` returns the real UTC window.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional, Sequence
from zoneinfo import ZoneInfo

from .models import GuardLog, Reading

UTC = timezone.utc
DRIFT_MIN_S = 30.0
BUFFERED_S = 600.0


def estimate_drift(readings: Sequence[Reading]) -> float:
    """Seconds the device clock is ahead (+) or behind (-) the collector clock; 0.0 when not measurable."""
    offs = [(r.ts - r.received_at).total_seconds() for r in readings
            if r.received_at is not None and (r.received_at - r.ts).total_seconds() <= BUFFERED_S]
    return statistics.median(offs) if offs else 0.0


def correct_drift(readings: Sequence[Reading], *, tag: str = "", log: Optional[GuardLog] = None) -> list[Reading]:
    log = log if log is not None else GuardLog()
    drift = estimate_drift(readings)
    if abs(drift) < DRIFT_MIN_S:
        return list(readings)
    drift = round(drift)
    if readings:
        log.add("clock_drift_corrected", min(r.ts for r in readings), tag, "ahead" if drift > 0 else "behind",
                f"device clock {abs(drift)} s {'ahead of' if drift > 0 else 'behind'} the collector: stamps moved by {-drift} s",
                amount=float(drift))
    return [replace(r, ts=r.ts - timedelta(seconds=drift)) for r in readings]


def order_and_dedupe(readings: Sequence[Reading], *, tag: str = "", log: Optional[GuardLog] = None) -> list[Reading]:
    log = log if log is not None else GuardLog()
    newest: Optional[datetime] = None
    for r in readings:
        if newest is not None and r.ts < newest:
            log.add("out_of_order", r.ts, tag, "arrived_late", f"reading from {r.ts:%H:%M:%S}Z arrived after a newer one: put back in order")
        newest = r.ts if newest is None or r.ts > newest else newest
    ordered = sorted(readings, key=lambda r: r.ts)       # stable: arrival order breaks ties
    kept: list[Reading] = []
    for r in ordered:
        if kept and kept[-1].ts == r.ts:
            if kept[-1].value == r.value:
                log.add("duplicate_dropped", r.ts, tag, "same_time_same_value", f"second copy of the reading at {r.ts:%H:%M:%S}Z dropped")
            else:
                log.add("duplicate_dropped", r.ts, tag, "same_time_other_value",
                        f"two different values at {r.ts:%H:%M:%S}Z: kept the first to arrive", severity="problem")
            continue
        kept.append(r)
    return kept


def local_to_utc(stamps: Sequence[datetime], zone: str, *, tag: str = "", log: Optional[GuardLog] = None) -> list[datetime]:
    """Naive local wall-clock stamps (in arrival order) to UTC."""
    log = log if log is not None else GuardLog()
    tz = ZoneInfo(zone)
    out: list[datetime] = []
    for s in stamps:
        first = s.replace(tzinfo=tz, fold=0)
        second = s.replace(tzinfo=tz, fold=1)
        a, b = first.astimezone(UTC), second.astimezone(UTC)
        ok_a = a.astimezone(tz).replace(tzinfo=None) == s
        ok_b = b.astimezone(tz).replace(tzinfo=None) == s
        if ok_a and ok_b and a != b:                   # the hour that happens twice
            chosen = a if not out or a >= out[-1] else b
            log.add("local_time_ambiguous", chosen, tag, "second_pass" if chosen == b else "first_pass",
                    f"{s:%Y-%m-%d %H:%M} happens twice: read as {chosen:%H:%M}Z")
        elif not ok_a and not ok_b:                    # the hour that does not exist
            chosen = a
            log.add("local_time_missing", chosen, tag, "skipped_hour", f"{s:%Y-%m-%d %H:%M} does not exist on this date: read as {a:%H:%M}Z")
        else:
            chosen = a
        out.append(chosen)
    return out


@dataclass(frozen=True)
class Shift:
    name: str
    start: time                                  # local wall clock
    end: time                                    # local wall clock; at or before start means the next day


@dataclass(frozen=True)
class ShiftCalendar:
    zone: str
    shifts: Sequence[Shift]

    def _bounds(self, shift: Shift, day: date) -> tuple[datetime, datetime]:
        tz = ZoneInfo(self.zone)
        start_local = datetime.combine(day, shift.start)
        end_day = day + timedelta(days=1) if shift.end <= shift.start else day
        end_local = datetime.combine(end_day, shift.end)
        return (start_local.replace(tzinfo=tz).astimezone(UTC), end_local.replace(tzinfo=tz).astimezone(UTC))

    def windows(self, day: date) -> list[tuple[str, datetime, datetime]]:
        """Every shift that STARTS on this local date, in UTC. A night shift belongs to the day it starts."""
        return sorted(((s.name, *self._bounds(s, day)) for s in self.shifts), key=lambda w: w[1])

    def window_for(self, instant: datetime) -> Optional[tuple[str, datetime, datetime]]:
        local_day = instant.astimezone(ZoneInfo(self.zone)).date()
        for d in (local_day - timedelta(days=1), local_day):
            for name, a, b in self.windows(d):
                if a <= instant < b:
                    return name, a, b
        return None

    def boundaries(self, day: date) -> list[datetime]:
        return sorted({t for _n, a, b in self.windows(day) for t in (a, b)})
