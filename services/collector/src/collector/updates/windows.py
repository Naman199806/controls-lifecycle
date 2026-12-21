"""Blocked windows: times of day (this PC's local clock) when an update must not start, e.g. shift start.

    {"start": "05:45", "end": "06:30", "days": [0, 1, 2, 3, 4]}     # days: 0 = Monday; omitted = every day

A window may cross midnight; its days are the days it starts on. An update takes up to the health timeout, so the
caller asks whether the whole span from now is clear, not just this minute.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping, Optional

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _minutes(v: Any) -> int:
    if not isinstance(v, str) or not _HHMM.match(v):
        raise ValueError(f"time must be HH:MM, got {v!r}")
    return int(v[:2]) * 60 + int(v[3:])


def check_window(w: Mapping[str, Any]) -> None:
    unknown = sorted(set(w) - {"start", "end", "days"})
    if unknown:
        raise ValueError(f"blocked window: unknown keys {', '.join(unknown)}")
    if _minutes(w.get("start")) == _minutes(w.get("end")):
        raise ValueError("blocked window: start and end are the same")
    days = w.get("days")
    if days is not None and (not isinstance(days, list) or not days
                             or not all(type(d) is int and 0 <= d <= 6 for d in days)):
        raise ValueError("blocked window: days must be a list of 0 (Monday) to 6 (Sunday)")


def _in_window(at: datetime, w: Mapping[str, Any]) -> bool:
    start, end = _minutes(w["start"]), _minutes(w["end"])
    now = at.hour * 60 + at.minute
    days = w.get("days")
    today, yesterday = at.weekday(), (at.weekday() - 1) % 7
    if start < end:
        return start <= now < end and (days is None or today in days)
    if now >= start:
        return days is None or today in days
    return now < end and (days is None or yesterday in days)


def blocked_now(windows: Iterable[Mapping[str, Any]], now: datetime, *, span_s: float = 0) -> Optional[Mapping[str, Any]]:
    """The first window that overlaps [now, now + span_s], or None."""
    rows = list(windows)
    moments = [now + timedelta(minutes=i) for i in range(int(span_s // 60) + 1)] + [now + timedelta(seconds=span_s)]
    for at in moments:
        for w in rows:
            if _in_window(at, w):
                return w
    return None
