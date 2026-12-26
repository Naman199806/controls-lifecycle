"""Parts per minute from a good-part counter (brief 341): what the 3D view's belts move at. Pure and deterministic.

Rule: the rate between two readings of the counter is the parts counted divided by the time between them. Readings
closer than a minute are taken together. Where the counter goes back, the readings are further apart than
``FRESH``, or a stretch could not be read, there is no rate (``None``): nothing is filled in.
Source: the machine's own good counter, as mapped and confirmed by a person in the connection's signal map.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Mapping, Optional, Sequence

from .signals import DEFAULT_STATE_RULE, StateRule

MIN_STEP = timedelta(seconds=60)
FRESH = timedelta(minutes=5)          # the live map's own limit for old data (live view, brief 86)
OLD_MIN = timedelta(seconds=150)


@dataclass(frozen=True)
class RateStep:
    start: datetime
    end: datetime
    per_min: Optional[float]


def rate_steps(readings: Sequence[tuple[datetime, float]],
               gaps: Sequence[tuple[datetime, datetime]] = ()) -> list[RateStep]:
    """`readings`: (time, counter value), oldest first."""
    if len(readings) < 2:
        return []
    cuts: list[tuple[datetime, float]] = [readings[0]]       # the readings the steps run between
    broken: list[bool] = []                                  # broken[i]: no rate between cuts[i] and cuts[i + 1]
    prev = readings[0]
    for ts, value in readings[1:]:
        bad = (value < prev[1] or ts - prev[0] > FRESH or any(a < ts and b > prev[0] for a, b in gaps))
        if bad:
            if cuts[-1] != prev:                             # the good part before the break is its own step
                cuts.append(prev)
                broken.append(False)
            cuts.append((ts, value))
            broken.append(True)
        elif ts - cuts[-1][0] >= MIN_STEP:
            cuts.append((ts, value))
            broken.append(False)
        prev = (ts, value)
    if cuts[-1] != prev:                                     # a tail under a minute joins the step before it
        if broken and not broken[-1]:
            cuts[-1] = prev
        else:
            cuts.append(prev)
            broken.append(False)
    out: list[RateStep] = []
    for (a, va), (b, vb), bad in zip(cuts, cuts[1:], broken):
        rate = None if bad else round((vb - va) * 60.0 / (b - a).total_seconds(), 4)
        if out and out[-1].per_min == rate and out[-1].end == a:
            out[-1] = RateStep(out[-1].start, b, rate)
        else:
            out.append(RateStep(a, b, rate))
    return out


def old_after(readings: Sequence[tuple[datetime, float]]) -> timedelta:
    """How long after its newest reading a counter still says how fast the machine goes: twice the usual time between
    its readings and half a minute, at least 150 s, never more than ``FRESH``."""
    times = [ts for ts, _ in readings[-6:]]
    spaces = sorted(b - a for a, b in zip(times, times[1:]))
    if not spaces:
        return OLD_MIN
    return min(FRESH, max(OLD_MIN, 2 * spaces[len(spaces) // 2] + timedelta(seconds=30)))


def running(value: Any, params: Mapping[str, Any]) -> Optional[bool]:
    """Whether a run-state reading means running, by the machine's mapped state values (else the default rule).
    None when the value or the rule cannot say."""
    if value is None:
        return None
    keys = ("running", "stopped", "faulted", "idle")
    try:
        rule = StateRule(**{k: tuple(params.get(k) or ()) for k in keys}) if any(params.get(k) for k in keys) \
            else DEFAULT_STATE_RULE
    except ValueError:
        return None
    state = rule.classify(value)
    return None if state is None else state == "running"


__all__ = ["FRESH", "MIN_STEP", "OLD_MIN", "RateStep", "old_after", "rate_steps", "running"]
