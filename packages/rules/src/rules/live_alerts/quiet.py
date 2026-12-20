"""Quiet by design (brief 290, point 3): one alert per cause per hour, grouped, with snooze and 'not useful'.

``LIVE-QUIET-HOUR-1``: for one cause on one line, the first hit raises the alert; later hits inside the hour only raise
its count. A chattering tag therefore costs one alert an hour, not one a flip. A snooze hides the cause until its end.
'Not useful' hides it for the person for ``NOT_USEFUL_HOURS`` and is counted for the alert-quality numbers (brief 240).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Mapping, Optional, Sequence

from .model import Candidate

WINDOW = timedelta(hours=1)
NOT_USEFUL_HOURS = 24
MAX_SNOOZE_HOURS = 24 * 7


@dataclass(frozen=True)
class Alert:
    group_key: str
    first: Candidate
    last: Candidate
    count: int
    first_at: datetime
    last_at: datetime


def one_per_hour(hits: Sequence[Candidate]) -> list[Alert]:
    """Hits for each cause, oldest first; a hit an hour or more after the alert's first starts the next alert."""
    out: list[Alert] = []
    open_by: dict[str, int] = {}
    for h in sorted(hits, key=lambda c: (c.at, c.group_key)):
        i = open_by.get(h.group_key)
        if i is not None and h.at - out[i].first_at < WINDOW:
            a = out[i]
            out[i] = Alert(a.group_key, a.first, h, a.count + 1, a.first_at, h.at)
        else:
            out.append(Alert(h.group_key, h, h, 1, h.at, h.at))
            open_by[h.group_key] = len(out) - 1
    return out


@dataclass(frozen=True)
class Choice:
    """What one person did with one cause: snooze until a time, or 'not useful' at a time."""
    snoozed_until: Optional[datetime] = None
    not_useful_at: Optional[datetime] = None
    acknowledged_at: Optional[datetime] = None


def hidden(choice: Optional[Choice], now: datetime) -> bool:
    if choice is None:
        return False
    if choice.snoozed_until and choice.snoozed_until > now:
        return True
    if choice.not_useful_at and now - choice.not_useful_at < timedelta(hours=NOT_USEFUL_HOURS):
        return True
    return False


def visible(alerts: Sequence[Alert], choices: Mapping[str, Choice], now: datetime) -> list[Alert]:
    return [a for a in alerts if not hidden(choices.get(a.group_key), now)]


def state_of(a: Alert, choice: Optional[Choice], still_true: bool) -> str:
    """open -> acknowledged -> resolved. Resolved is decided by the facts (the condition cleared), never by a click."""
    if not still_true:
        return "resolved"
    return "acknowledged" if choice and choice.acknowledged_at and choice.acknowledged_at >= a.first_at else "open"
