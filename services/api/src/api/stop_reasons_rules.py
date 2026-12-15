"""Stop reasons (brief 211): the fixed rules. No database, no LLM, no network.

* ``suggest``: a reason is suggested from two fixed rules only, in this order:
    1. the PLC fault code is mapped to a reason in the plant's fault map (brief 213);
    2. the last stop of the same machine with the same fault code, that ended within ``SUGGEST_WINDOW_MIN`` minutes
       before this one began, was given a reason: the same reason.
  The operator confirms; nothing is saved by a suggestion. No AI picks reasons.
* ``split``: one stop with two causes is cut at a time inside it; the original stop is untouched.
* ``check_merge``: two or more short stops of one machine that had one cause are given that one reason together.
* ``coverage``: share of downtime minutes that have a reason, per window (shift), from the stops, their
  reasons and their splits. Minutes of a split stop count per part.
* ``top_reason_ids``: the tiles shown first: the plant's most used reasons.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, Mapping, Optional, Sequence

LONG_STOP_MIN = 10            # default plant threshold: a longer stop asks for a reason as soon as it ends
SUGGEST_WINDOW_MIN = 60
MERGE_MAX_STOPS = 5
MERGE_MAX_GAP_MIN = 30
TOP_TILES = 6
MIN_SPLIT_PART_SECONDS = 60


class StopRuleError(ValueError):
    """The action is not allowed; the message says why in plain words."""


def norm_fault(code: Optional[str]) -> Optional[str]:
    """Fault codes compare without case and spaces: 'f21 ' == 'F21'."""
    c = (code or "").strip().upper()
    return c or None


@dataclass(frozen=True)
class Reason:
    id: str
    label: str            # the leaf's own name
    path: str             # "Breakdown › Filler › Jam at infeed"
    big_loss: Optional[str] = None


@dataclass(frozen=True)
class StopRec:
    id: str
    machine_id: str
    started_at: datetime
    ended_at: Optional[datetime]      # None while the stop is open
    fault_code: Optional[str] = None
    planned: bool = False


@dataclass(frozen=True)
class Given:
    """A reason in force for a stop (or for one part of it)."""
    stop_id: str
    segment: int
    reason_id: str
    reason_label: str
    fault_code: Optional[str]
    at: datetime


@dataclass(frozen=True)
class Suggestion:
    reason_id: str
    reason_label: str
    rule: str                 # fault_map | same_as_last_stop
    text: str                 # "Suggested: Jam at infeed (fault F21)"
    basis: str                # the rule in words, shown under the button


def minutes(start: datetime, end: Optional[datetime]) -> Optional[float]:
    return None if end is None else max(0.0, (end - start).total_seconds() / 60)


def duration_min(stop: StopRec) -> Optional[float]:
    m = minutes(stop.started_at, stop.ended_at)
    return None if m is None else round(m, 1)


def needs_reason_now(stop: StopRec, *, has_reason: bool, threshold_min: float = LONG_STOP_MIN) -> bool:
    """A finished, unplanned stop longer than the threshold asks for its reason as soon as it ends."""
    d = minutes(stop.started_at, stop.ended_at)
    return d is not None and not has_reason and not stop.planned and d > threshold_min


def suggest(stop: StopRec, *, reasons: Mapping[str, Reason], fault_map: Mapping[str, str],
            earlier: Sequence[tuple[StopRec, Given]], window_min: int = SUGGEST_WINDOW_MIN) -> Optional[Suggestion]:
    """``earlier``: other stops of any machine with the reason in force for their whole (segment 0) or first part."""
    code = norm_fault(stop.fault_code)
    if code is None:
        return None
    mapped = fault_map.get(code)
    if mapped and mapped in reasons:
        r = reasons[mapped]
        return Suggestion(r.id, r.label, "fault_map", f"Suggested: {r.label} (fault {code})",
                          f"Fault {code} is mapped to this reason in the plant's fault map.")
    best: Optional[tuple[StopRec, Given]] = None
    for other, given in earlier:
        if other.id == stop.id or other.machine_id != stop.machine_id or other.ended_at is None:
            continue
        if norm_fault(other.fault_code) != code or given.reason_id not in reasons:
            continue
        gap = (stop.started_at - other.ended_at).total_seconds() / 60
        if gap < 0 or gap > window_min:
            continue
        if best is None or other.ended_at > best[0].ended_at:  # type: ignore[operator]
            best = (other, given)
    if best is None:
        return None
    r = reasons[best[1].reason_id]
    return Suggestion(r.id, r.label, "same_as_last_stop", f"Suggested: {r.label} (fault {code})",
                      f"The last stop with fault {code} on this machine, within {window_min} minutes, was given this reason.")


def top_reason_ids(history: Iterable[str], valid: Iterable[str], n: int = TOP_TILES) -> list[str]:
    """Most used first; ties by id so the order is the same on every phone."""
    ok = set(valid)
    counts = Counter(r for r in history if r in ok)
    return [r for r, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


def split(stop: StopRec, at: datetime) -> tuple[tuple[datetime, datetime], tuple[datetime, datetime]]:
    """The two parts of a finished stop cut at ``at``. Each part must be at least a minute long."""
    if stop.ended_at is None:
        raise StopRuleError("A stop that is still running cannot be split yet.")
    if at.tzinfo is None:
        raise StopRuleError("The split time needs a time zone.")
    if (at - stop.started_at).total_seconds() < MIN_SPLIT_PART_SECONDS or (stop.ended_at - at).total_seconds() < MIN_SPLIT_PART_SECONDS:
        raise StopRuleError("Each part must be at least one minute long: pick a time inside the stop.")
    return (stop.started_at, at), (at, stop.ended_at)


def check_merge(stops: Sequence[StopRec], *, with_reason: Iterable[str] = (), threshold_min: float = LONG_STOP_MIN) -> None:
    """Raise StopRuleError unless these stops may be given one reason together."""
    if len(stops) < 2:
        raise StopRuleError("Pick at least two stops to merge.")
    if len(stops) > MERGE_MAX_STOPS:
        raise StopRuleError(f"At most {MERGE_MAX_STOPS} stops can be merged at once.")
    if len({s.machine_id for s in stops}) != 1:
        raise StopRuleError("Only stops of one machine can be merged.")
    done = set(with_reason)
    if any(s.id in done for s in stops):
        raise StopRuleError("A stop that already has a reason cannot be merged: it keeps its reason.")
    if any(s.ended_at is None for s in stops):
        raise StopRuleError("A stop that is still running cannot be merged yet.")
    if any(s.planned for s in stops):
        raise StopRuleError("Planned stops are not merged.")
    if any((minutes(s.started_at, s.ended_at) or 0) > threshold_min for s in stops):
        raise StopRuleError(f"Only short stops (up to {threshold_min:g} minutes each) are merged. Give a long stop its own reason.")
    ordered = sorted(stops, key=lambda s: s.started_at)
    for a, b in zip(ordered, ordered[1:]):
        gap = (b.started_at - a.ended_at).total_seconds() / 60  # type: ignore[operator]
        if gap < 0:
            raise StopRuleError("These stops overlap, so they cannot be merged.")
        if gap > MERGE_MAX_GAP_MIN:
            raise StopRuleError(f"These stops are more than {MERGE_MAX_GAP_MIN} minutes apart: not one cause.")


# ---- coverage ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Window:
    key: str
    label: str
    start: datetime
    end: datetime


@dataclass(frozen=True)
class CoverageRow:
    key: str
    label: str
    start: datetime
    end: datetime
    downtime_minutes: float
    with_reason_minutes: float
    pct: Optional[float]          # None: no downtime in the window, so nothing to cover (never 100 %)


def _overlap(a0: datetime, a1: datetime, b0: datetime, b1: datetime) -> float:
    return max(0.0, (min(a1, b1) - max(a0, b0)).total_seconds() / 60)


def parts(stop: StopRec, split_at: Optional[datetime]) -> list[tuple[int, datetime, datetime]]:
    if stop.ended_at is None:
        return []
    if split_at is not None and stop.started_at < split_at < stop.ended_at:
        return [(0, stop.started_at, split_at), (1, split_at, stop.ended_at)]
    return [(0, stop.started_at, stop.ended_at)]


def coverage(windows: Sequence[Window], stops: Sequence[StopRec], reasons: Iterable[Given],
             splits: Optional[Mapping[str, datetime]] = None) -> list[CoverageRow]:
    """Unplanned downtime minutes with a reason / all unplanned downtime minutes, per window.

    Only finished, unplanned stops count. A split stop counts per part; a part without its own reason is uncovered.
    """
    splits = splits or {}
    covered = {(g.stop_id, g.segment) for g in reasons}
    out: list[CoverageRow] = []
    for w in windows:
        total = with_r = 0.0
        for s in stops:
            if s.planned:
                continue
            for seg, p0, p1 in parts(s, splits.get(s.id)):
                m = _overlap(p0, p1, w.start, w.end)
                total += m
                if (s.id, seg) in covered:
                    with_r += m
        out.append(CoverageRow(w.key, w.label, w.start, w.end, round(total, 1), round(with_r, 1),
                               None if total <= 0 else round(100 * with_r / total, 1)))
    return out


def overall(rows: Sequence[CoverageRow]) -> Optional[float]:
    total = sum(r.downtime_minutes for r in rows)
    return None if total <= 0 else round(100 * sum(r.with_reason_minutes for r in rows) / total, 1)


def day_windows(end: datetime, days: int) -> list[Window]:
    """Fallback when the line has no shift calendar: whole days ending at ``end``."""
    return [Window(f"d{i}", f"Day {i + 1}", end - timedelta(days=days - i), end - timedelta(days=days - i - 1)) for i in range(days)]
