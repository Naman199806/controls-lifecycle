"""Nothing forgotten at shift change (brief 359): fixed rules, no model.

* ``carried``: how long an open item has been carried. With the line's shift calendar: the number of its shifts during
  which the item was open (the shift it was opened in and the one being handed over both count). With no calendar: whole
  calendar days (UTC). Source: the plant's own shift calendar (``line_shift_calendar``).
* ``suggest``: what Racklore suggests for the first hour: safety first, then what stops the line, then what is due;
  oldest first inside each group; never more than three. A person picks and names who.
* Weekly review limits: a temporary repair older than 7 days; an item carried more than 5 shifts (days with no
  calendar).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Optional, Sequence

from .shift import Calendar, shift_windows

UTC = timezone.utc
MAX_PICKS = 3
REVIEW_CARRIED = 5
REVIEW_AGE = timedelta(days=7)
_CHUNK = timedelta(days=30)
_PARTS_OF_DAY = ("night", "morning", "afternoon", "evening")
RULE = "Suggested by a fixed rule: safety first, then what stops the line, then what is due. Oldest first. At most three."


@dataclass(frozen=True)
class Carried:
    count: int
    unit: str                      # shifts | days
    since: date                    # the production day (shifts) or calendar day (days) it was opened on
    since_shift: Optional[str]


@dataclass(frozen=True)
class Item:
    ref: str
    safety: bool
    stops_line: bool
    due_on: Optional[date]
    opened_at: datetime


@dataclass(frozen=True)
class Suggestion:
    ref: str
    why: str                       # safety | stops | due


def carried(cal: Optional[Calendar], opened_at: datetime, as_of: datetime) -> Carried:
    """How long the item has been open at ``as_of``, in shifts of ``cal`` or, with none, in days."""
    if cal is None:
        opened = opened_at.astimezone(UTC).date()
        return Carried(max((as_of.astimezone(UTC).date() - opened).days, 0), "days", opened, None)
    seen: set[tuple[datetime, str]] = set()
    first = None
    lo = opened_at
    while lo < as_of:
        for w in shift_windows(cal, lo, min(lo + _CHUNK, as_of)):
            if w.end > opened_at and w.start < as_of:
                seen.add((w.start, w.name))
                if first is None or w.start < first.start:
                    first = w
        lo += _CHUNK
    if first is None:
        return Carried(0, "shifts", opened_at.astimezone(UTC).date(), None)
    return Carried(len(seen), "shifts", first.day, first.name)


def words(got: Carried, as_of: datetime) -> str:
    """"open for 4 shifts, since Tuesday night". The web says the same in the person's language."""
    if got.count == 0:
        return "opened today" if got.unit == "days" else "new, not yet through a shift"
    near = (as_of.astimezone(UTC).date() - got.since).days <= 6
    since = got.since.strftime("%A") if near else f"{got.since.day} {got.since.strftime('%b')}"
    if got.since_shift:
        name = got.since_shift
        since += f" {name.lower()}" if name.lower() in _PARTS_OF_DAY else f", {name} shift"
    unit = got.unit[:-1] if got.count == 1 else got.unit
    return f"open for {got.count} {unit}, since {since}"


def carried_too_long(got: Carried) -> bool:
    return got.count > REVIEW_CARRIED


def older_than_a_week(saved_at: datetime, now: datetime) -> bool:
    return now - saved_at > REVIEW_AGE


def suggest(items: Sequence[Item], today: date) -> list[Suggestion]:
    ranked = []
    for i in items:
        if i.safety:
            ranked.append((0, 0, i.opened_at, i.ref, "safety"))
        elif i.stops_line:
            ranked.append((1, 0, i.opened_at, i.ref, "stops"))
        elif i.due_on is not None and i.due_on <= today:
            ranked.append((2, i.due_on.toordinal(), i.opened_at, i.ref, "due"))
    return [Suggestion(ref, why) for *_, ref, why in sorted(ranked)[:MAX_PICKS]]
