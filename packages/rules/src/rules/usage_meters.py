"""Maintenance by usage (brief 217): meter maths, due logic and the forecast. Fixed rules, no LLM, no clock, no I/O
(the caller passes ``today`` and the readings).

Meters per machine:
  run_hours   time the mapped state signal said "running"; time inside a data gap is not counted
  cycles      (good + reject counts) / parts per cycle: press strokes, filler cycles
  parts       the good count
Counters go through ``rules.data_quality.counter_deltas`` (brief 214), so a reset or a rollover is never negative
production, and what a counter accumulated across a gap is counted when it comes back.

A plan is due by usage or calendar, whichever comes first. Read-only toward plant systems; decides nothing about parts.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence

from .data_quality import Interval, Sample, counter_deltas, merge, running_windows
from .signals import DEFAULT_STATE_RULE, StateRule

USAGE_KINDS = ("run_hours", "cycles", "parts")
UNITS = {"run_hours": "run hours", "cycles": "cycles", "parts": "parts", "days": "days"}
DEFAULT_WARN_PCT = 90
RATE_DAYS = 14


def day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def days_between(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def _split(a: datetime, b: datetime) -> list[tuple[date, float]]:
    """Seconds of [a, b) on each UTC day."""
    out = []
    while a < b:
        d = a.astimezone(timezone.utc).date()
        cut = min(b, day_start(d + timedelta(days=1)))
        out.append((d, (cut - a).total_seconds()))
        a = cut
    return out


def _without(windows: Sequence[Interval], holes: Sequence[Interval]) -> list[Interval]:
    out: list[Interval] = []
    for a, b in windows:
        for x, y in merge(holes):
            if y <= a or x >= b:
                continue
            if x > a:
                out.append((a, x))
            a = max(a, y)
        if b > a:
            out.append((a, b))
    return out


def daily_run_hours(state: Sequence[Sample], *, start: datetime, end: datetime, rule: StateRule = DEFAULT_STATE_RULE,
                    gaps: Sequence[Interval] = ()) -> dict[date, float]:
    """Run hours per UTC day in [start, end). ``state`` should include the last reading before ``start`` so the state
    at midnight is known. A state holds until the next reading (sources often report only on change); ``gaps`` are
    times the collector was known to be silent, and are not counted."""
    seconds: dict[date, float] = {}
    for a, b in _without(running_windows(state, end, rule), gaps):
        for d, sec in _split(max(a, start), min(b, end)):
            seconds[d] = seconds.get(d, 0.0) + sec
    return {d: round(s / 3600.0, 4) for d, s in seconds.items()}


def daily_counts(samples: Sequence[Sample], *, start: datetime, end: datetime, counter_max: Optional[float] = None
                 ) -> dict[date, float]:
    """Counted units per UTC day. A delta belongs to the day of the reading that showed it."""
    out: dict[date, float] = {}
    deltas, _events = counter_deltas(samples, counter_max=counter_max)
    for ts, n in deltas:
        if start <= ts < end:
            d = ts.astimezone(timezone.utc).date()
            out[d] = out.get(d, 0.0) + n
    return out


def spread_manual(prev_day: Optional[date], prev_value: Optional[float], day: date, value: float, *,
                  reset: bool = False) -> dict[date, float]:
    """Usage per day from two hand-read meter values: spread evenly over the days since the last one. The first
    reading only sets the starting point. ``reset``: the meter was zeroed or replaced, so ``value`` is all new use.
    A lower value without ``reset`` is an error."""
    if not math.isfinite(value) or value < 0:
        raise ValueError("a meter reading is a number of 0 or more")
    if prev_day is None or prev_value is None:
        return {day: 0.0}
    if day <= prev_day:
        raise ValueError("a reading must be for a later day than the last one")
    if value < prev_value and not reset:
        raise ValueError(f"the reading is lower than the last one ({prev_value:g}); mark it as reset if the meter "
                         "was zeroed or replaced")
    used = value if reset else value - prev_value
    days = days_between(prev_day + timedelta(days=1), day)
    return {d: used / len(days) for d in days}


def daily_rate(usage: Mapping[date, float], *, today: date, first_day: Optional[date]) -> Optional[float]:
    """Average per day over the last RATE_DAYS complete days (fewer when the meter is younger). None with no
    complete day yet."""
    if first_day is None or first_day >= today:
        return None
    n = min(RATE_DAYS, (today - first_day).days)
    return sum(usage.get(today - timedelta(days=i), 0.0) for i in range(1, n + 1)) / n


@dataclass(frozen=True)
class Criterion:
    kind: str                    # run_hours | cycles | parts | days
    every: float
    used: float                  # since the last service


@dataclass(frozen=True)
class CriterionStatus:
    kind: str
    every: float
    used: float
    remaining: float
    pct: int
    state: str                   # ok | warning | due
    days_left: Optional[int]     # None: no usage at the current rate, so it cannot be forecast


@dataclass(frozen=True)
class PlanStatus:
    state: str                   # ok | warning | due
    criteria: tuple[CriterionStatus, ...]
    days_left: Optional[int]
    text: str


_ORDER = {"ok": 0, "warning": 1, "due": 2}


def evaluate(criteria: Sequence[Criterion], *, warn_pct: int = DEFAULT_WARN_PCT,
             rates: Mapping[str, Optional[float]] = {}) -> PlanStatus:  # noqa: B006  (never mutated)
    """Due by whichever comes first. ``rates``: units per day for each usage kind (calendar days run at 1 a day)."""
    out = []
    for c in criteria:
        ratio = c.used / c.every
        state = "due" if ratio >= 1 - 1e-9 else "warning" if ratio * 100 >= warn_pct - 1e-9 else "ok"
        remaining = max(0.0, c.every - c.used)
        rate = 1.0 if c.kind == "days" else rates.get(c.kind)
        days = 0 if state == "due" else math.ceil(remaining / rate - 1e-9) if rate else None
        out.append(CriterionStatus(c.kind, c.every, round(c.used, 2), round(remaining, 2), int(ratio * 100 + 1e-9),
                                   state, days))
    state = max((c.state for c in out), key=_ORDER.__getitem__, default="ok")
    known = [c for c in out if c.days_left is not None]
    days_left = min((c.days_left for c in known), default=None)
    return PlanStatus(state, tuple(out), days_left, _forecast_text(state, days_left, known))


def _forecast_text(state: str, days: Optional[int], known: Sequence[CriterionStatus]) -> str:
    if state == "due":
        return "due now"
    if days is None:
        return "no forecast: no usage in the last 14 days"
    first = min(known, key=lambda c: (c.days_left, c.kind != "days"))
    when = f"due in about {days} day{'' if days == 1 else 's'}"
    return f"{when} by the calendar" if first.kind == "days" else f"{when} at the current rate"


def plan_criteria(plan: Any, usage: Mapping[str, Mapping[date, float]], today: date) -> list[Criterion]:
    """What a plan asks for and what has been used since its last service. ``plan`` is read by attribute
    (every_run_hours, every_cycles, every_parts, every_days, base_on, base_run_hours, base_cycles, base_parts), so the
    store and the rules stay apart. ``usage``: per kind, usage per day."""
    out = []
    for kind in USAGE_KINDS:
        every = getattr(plan, f"every_{kind}")
        if every:
            total = sum(n for d, n in usage.get(kind, {}).items() if d >= plan.base_on)
            out.append(Criterion(kind, every, max(0.0, total - getattr(plan, f"base_{kind}"))))
    if plan.every_days:
        out.append(Criterion("days", plan.every_days, max(0, (today - plan.base_on).days)))
    return out


def due_reason(status: PlanStatus) -> str:
    """The sentence a PM ticket carries: which limit was reached."""
    return "; ".join(f"{c.used:g} {UNITS[c.kind]} of {c.every:g}" for c in status.criteria if c.state == "due")


def may_auto_create(status: PlanStatus, flagged_kinds: Sequence[str]) -> bool:
    """Brief 214: a limit reached on a meter flagged "check this" only suggests a ticket. A limit reached on a trusted
    meter, or on the calendar, creates it."""
    return any(c.state == "due" and c.kind not in flagged_kinds for c in status.criteria)


__all__ = ["due_reason", "may_auto_create", "plan_criteria", "Criterion", "CriterionStatus", "DEFAULT_WARN_PCT", "PlanStatus", "RATE_DAYS", "UNITS", "USAGE_KINDS",
           "daily_counts", "daily_rate", "daily_run_hours", "day_start", "days_between", "evaluate", "spread_manual"]
