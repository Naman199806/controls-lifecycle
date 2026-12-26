"""Fix it from the map (brief 344): two fixed rules. Pure: no clock, no I/O, no LLM.

``history``: what was written down the last times this happened, the same words counted as one fix, newest first.
Nothing is ranked by likelihood and no part is judged: each entry cites the record it came from.

``released_by_running``: "I'm on it" lets go once the machine has run for ``RUN_AGAIN`` without a break, counted
from the tap. Only "running" counts; a machine with no data is not running.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Optional, Sequence

RUN_AGAIN = timedelta(minutes=5)
MAX_HISTORY = 5
MAX_DATES = 5
_WORDS = re.compile(r"\w+")
Kind = Literal["ticket", "stop_reason"]


@dataclass(frozen=True)
class Past:
    """One time somebody wrote down what was done: a closed ticket's fix, or a confirmed stop reason."""
    what: str
    at: datetime
    kind: Kind
    ref: str                          # ticket id or stop id
    parts: tuple[str, ...] = ()
    number: Optional[int] = None      # ticket number


@dataclass(frozen=True)
class Fix:
    what: str                         # as written the newest time
    kind: Kind
    times: int
    last_at: datetime
    dates: tuple[datetime, ...]       # newest first, at most MAX_DATES
    parts: tuple[str, ...]
    ref: str
    number: Optional[int]


def history(entries: Sequence[Past], *, limit: int = MAX_HISTORY) -> list[Fix]:
    groups: dict[tuple[str, str], list[Past]] = {}
    for e in sorted(entries, key=lambda e: (e.at, e.ref), reverse=True):
        key = " ".join(_WORDS.findall(e.what.lower()))
        if key:
            groups.setdefault((e.kind, key), []).append(e)
    out = []
    for (kind, _), got in groups.items():
        parts = tuple(dict.fromkeys(p for e in got for p in e.parts))
        out.append(Fix(got[0].what, kind, len(got), got[0].at, tuple(e.at for e in got[:MAX_DATES]), parts,
                       got[0].ref, got[0].number))
    out.sort(key=lambda f: (f.last_at, f.kind == "ticket"), reverse=True)
    return out[:limit]


def released_by_running(taken_at: datetime, stops: Sequence[tuple[datetime, Optional[datetime]]], *,
                        state: str, state_since: Optional[datetime], now: datetime) -> bool:
    """``stops`` are (start, end) of every recorded stop that had not ended when the claim was taken; end None is open."""
    free = taken_at                   # the machine may have been running since this moment
    for start, end in sorted(stops, key=lambda s: s[0]):
        if start - free >= RUN_AGAIN:
            return True               # it ran long enough between two stops
        if end is None:
            return False
        free = max(free, end)
    if state != "running":
        return False
    since = max(free, state_since) if state_since else free
    return now - since >= RUN_AGAIN
