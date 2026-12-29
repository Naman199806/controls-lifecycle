"""The verdicts of "Test on one machine" (brief 374): what a person saw at the machine beside what we measured.

Source of every limit and cause: docs/connect/test-before-plant.md, "Test on one machine". The limits are fixed when the
run starts and are written on the page before it. Deterministic, no LLM. It only compares: no value read from the plant
and no tap is ever changed to make a line pass. It says nothing about safety or compatibility.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any, Optional, Sequence

PASS, FAIL, UNSURE, NOT_TRIED = "pass", "fail", "cannot_say", "not_tried"
DEFAULT_MINUTES, MIN_MINUTES, MAX_MINUTES = 120, 30, 480


@dataclass(frozen=True)
class Limits:
    minutes: int = DEFAULT_MINUTES
    stop_s: float = 10.0            # a stop's start and end, or the PLC's own cycle if slower
    counter_read_s: float = 10.0    # parts made this long before each counter entry are the reading's own slack
    clock_s: float = 10.0
    late_p95_s: float = 60.0
    read_share: float = 0.98
    min_minutes: int = MIN_MINUTES  # less than this is too little to pass anything
    pull_minutes: float = 4.0       # a shorter cable pull proves nothing (five are asked for)


def limits_for(minutes: int, plc_cycle_s: Optional[float]) -> Limits:
    return Limits(minutes=minutes, stop_s=max(10.0, float(plc_cycle_s or 0)))


@dataclass(frozen=True)
class Tap:
    kind: str                       # stopped running counter_start counter_end cable_out cable_in cable_skip undo
    at: datetime
    value: Optional[int] = None


@dataclass(frozen=True)
class Observed:
    """What was measured in [start, end) for the one machine."""
    stops: Sequence[tuple[datetime, datetime]] = ()                 # not-running stretches, unread time cut out
    states: Sequence[tuple[datetime, Optional[str]]] = ()           # each run-state reading and what the map calls it
    counts: Optional[Sequence[tuple[datetime, float]]] = None       # good counter readings; None: no counter mapped
    gaps: Sequence[tuple[datetime, datetime]] = ()
    reading: Optional[Sequence[tuple[datetime, datetime]]] = None   # None: the collector does not report it
    arrivals: Sequence[tuple[datetime, datetime]] = ()              # (the value's own time, when it reached us)


@dataclass
class Line:
    key: str
    verdict: str
    theirs: Optional[float] = None
    ours: Optional[float] = None
    reason: Optional[str] = None    # why it cannot say
    cause: Optional[str] = None     # why it failed: the likely cause by fixed rules


@dataclass
class StopPair:
    theirs_start: Optional[datetime] = None
    theirs_end: Optional[datetime] = None
    ours_start: Optional[datetime] = None
    ours_end: Optional[datetime] = None
    ok: bool = False


@dataclass
class Result:
    overall: str
    lines: list[Line] = field(default_factory=list)
    stops: list[StopPair] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def standing(taps: Sequence[Tap]) -> list[Tap]:
    """The taps that count: an undo takes back the one before it. Nothing is deleted from the record."""
    out: list[Tap] = []
    for t in sorted(taps, key=lambda t: t.at):
        if t.kind == "undo":
            if out:
                out.pop()
        else:
            out.append(t)
    return out


def seen_stops(taps: Sequence[Tap]) -> list[tuple[datetime, Optional[datetime]]]:
    """"It stopped now" to "it runs again". A second "stopped" before "runs again" changes nothing."""
    out: list[tuple[datetime, Optional[datetime]]] = []
    open_: Optional[datetime] = None
    for t in taps:
        if t.kind == "stopped" and open_ is None:
            open_ = t.at
        elif t.kind == "running" and open_ is not None:
            out.append((open_, t.at))
            open_ = None
    if open_ is not None:
        out.append((open_, None))
    return out


def _overlaps(a: datetime, b: datetime, spans: Sequence[tuple[datetime, datetime]]) -> bool:
    return any(a < y and b > x for x, y in spans)


def _seconds(spans: Sequence[tuple[datetime, datetime]], start: datetime, end: datetime) -> float:
    """Seconds of [start, end) covered by the spans, each second once."""
    total, upto = 0.0, start
    for a, b in sorted(spans):
        a, b = max(a, upto), min(b, end)
        if b > a:
            total, upto = total + (b - a).total_seconds(), b
    return total


def _match(seen, ours, tol: timedelta) -> dict[int, int]:
    """Seen stop index -> measured stop index, nearest start first, both ends within the limit."""
    found = sorted((abs((o[0] - a).total_seconds()), i, j) for i, (a, b) in enumerate(seen)
                   for j, o in enumerate(ours)
                   if abs(o[0] - a) <= tol and (b is None or abs(o[1] - b) <= tol))
    out: dict[int, int] = {}
    used: set[int] = set()
    for _d, i, j in found:
        if i not in out and j not in used:
            out[i] = j
            used.add(j)
    return out


def _shifted(seen, ours, tol: timedelta) -> bool:
    """Every missed stop has a measured one of the same length, all moved the same way: a clock, not the machine."""
    moves = []
    for a, b in seen:
        if b is None:
            continue
        same = [o[0] - a for o in ours if abs((o[1] - o[0]) - (b - a)) <= tol and tol < abs(o[0] - a) <= timedelta(hours=1)]
        if not same:
            return False
        moves.append(min(same, key=abs))
    return bool(moves) and max(moves) - min(moves) <= tol


def _stop_cause(missed, seen, ours, matched, obs: Observed, tol: timedelta, offset: Optional[float]) -> str:
    if (offset is not None and abs(offset) > tol.total_seconds()) or (missed and _shifted(missed, ours, tol)):
        return "slow_clock"
    if not missed:                                      # only stops nobody saw
        return "wrong_machine" if seen and not matched else "state_value_unseen"
    if any(_overlaps(a, b or a + tol, obs.gaps) for a, b in missed):
        return "lost_values"
    moved = [(ts, state) for ts, state in obs.states
             if any(abs(ts - a) <= tol or (b is not None and abs(ts - b) <= tol) for a, b in missed)]
    # the run-state tag did not move when the machine did: it is another machine's tag (or not a state tag)
    return "state_value" if moved else "wrong_machine"


def _lags(obs: Observed, start: datetime, end: datetime, skip) -> list[float]:
    return sorted((got - ts).total_seconds() for ts, got in obs.arrivals
                  if start <= ts < end and not any(a <= ts < b for a, b in skip))


def _pct(values: list[float], q: float) -> float:
    return values[min(len(values) - 1, int(q * len(values)))]


def judge(limits: Limits, start: datetime, end: datetime, taps: Sequence[Tap], obs: Observed) -> Result:
    """One line per question, then the overall: fail if any line fails, else "cannot say" if any line cannot say."""
    taps = standing([t for t in taps if start <= t.at <= end])
    tol = timedelta(seconds=limits.stop_s)
    short = (end - start) < timedelta(minutes=limits.min_minutes)
    by = {k: [t for t in taps if t.kind == k] for k in ("counter_start", "counter_end", "cable_out", "cable_in")}
    out_at = by["cable_out"][0].at if by["cable_out"] else None
    in_at = next((t.at for t in by["cable_in"] if out_at is not None and t.at > out_at), None)
    pulled = [(out_at - tol, (in_at or end) + tol)] if out_at is not None else []

    # -- the clock first: it explains missed stops
    lags = _lags(obs, start - timedelta(hours=1), end + timedelta(hours=1), ())
    offset = round(lags[0], 1) if len(lags) >= 5 else None          # the quickest value: transit is near zero
    clock = Line("clock", UNSURE, ours=offset, theirs=0.0 if offset is not None else None, reason="too_few_values")
    if offset is not None:
        ok = abs(offset) <= limits.clock_s
        clock = Line("clock", PASS if ok else FAIL, 0.0, offset, cause=None if ok else "slow_clock")

    # -- stops
    seen = seen_stops(taps)
    ours = list(obs.stops)
    matched = _match(seen, ours, tol)
    pairs = [StopPair(a, b, *(ours[matched[i]] if i in matched else (None, None)), ok=i in matched)
             for i, (a, b) in enumerate(seen)]
    used = set(matched.values())
    unseen = []
    for j, (a, b) in enumerate(ours):
        if j in used:
            continue
        # under way at the start or end, or shorter than the limit: nobody could be expected to tap it
        edge = a <= start or b >= end or (b - a) <= tol
        if not edge:
            unseen.append((a, b))
            pairs.append(StopPair(None, None, a, b, False))
    pairs.sort(key=lambda p: p.theirs_start or p.ours_start)
    missed = [s for i, s in enumerate(seen) if i not in matched]
    judged_ours = len(used) + len(unseen)
    nothing = not seen and not judged_ours
    seen_line = Line("stops_seen", UNSURE, len(seen), len(matched), reason="no_stop")
    if seen:
        seen_line = Line("stops_seen", FAIL if missed else PASS, len(seen), len(matched))
        if missed:
            seen_line.cause = _stop_cause(missed, seen, ours, matched, obs, tol, offset)
    extra = Line("stops_unseen", UNSURE, len(seen), judged_ours, reason="no_stop")
    if not nothing:
        extra = Line("stops_unseen", FAIL if unseen else PASS, len(seen), judged_ours)
        if unseen:
            extra.cause = _stop_cause(missed, seen, ours, matched, obs, tol, offset)

    # -- parts against the machine's own counter
    parts = Line("parts", UNSURE, reason="no_counter_entries")
    first, last = (by["counter_start"] or [None])[0], (by["counter_end"] or [None])[-1]
    if obs.counts is None:
        parts.reason = "no_counter_mapped"
    elif first and last and last.at > first.at:
        theirs = float(last.value - first.value)
        steps, resets, prev = [], 0, None
        for ts, v in sorted(obs.counts):
            if prev is not None:
                if v < prev[1]:
                    resets += 1 if first.at < ts <= last.at else 0
                steps.append((prev[0], ts, v - prev[1] if v >= prev[1] else v))
            prev = (ts, v)
        read = timedelta(seconds=limits.counter_read_s)
        kept = [x for x in steps if not _overlaps(x[0], x[1], obs.gaps)]
        counted = sum(d for _a, ts, d in kept if first.at < ts <= last.at)
        slack = sum(d for t in (first, last) for _a, ts, d in kept if t.at - read < ts <= t.at)
        parts = Line("parts", PASS, theirs, counted)
        if theirs == 0 and counted == 0:
            parts.verdict, parts.reason = UNSURE, "no_parts"
        elif theirs < 0 or abs(theirs - counted) > slack:
            parts.verdict = FAIL
            parts.cause = ("counter_reset" if resets or theirs < 0 else
                           "lost_values" if any(_overlaps(first.at, last.at, [g]) for g in obs.gaps) else
                           "wrong_counter")

    # -- the cable
    outage = Line("outage", NOT_TRIED)
    if out_at is not None and in_at is None:
        outage = Line("outage", UNSURE, reason="not_back")
    elif out_at is not None:
        away = round((in_at - out_at).total_seconds() / 60, 1)
        lost = round(sum(_seconds([g], *pulled[0]) for g in obs.gaps) / 60, 1)
        late = any(out_at <= ts < in_at and (got - ts).total_seconds() > limits.late_p95_s for ts, got in obs.arrivals)
        broke = obs.reading is not None and _seconds(obs.reading, out_at, in_at) < (in_at - out_at).total_seconds() - 60
        outage = Line("outage", PASS, away, lost)
        if lost > 0:
            outage.verdict, outage.cause = FAIL, "lost_values"
        elif away < limits.pull_minutes:
            outage.verdict, outage.reason = UNSURE, "pull_too_short"
        elif not any(got > in_at for _ts, got in obs.arrivals):
            outage.verdict, outage.reason = UNSURE, "nothing_since"
        elif not (late or broke):
            outage.verdict, outage.reason = UNSURE, "no_effect"

    # -- how late values came, and the share of time read (the pulled cable is left out of both)
    own = _lags(obs, start, end, pulled)
    lateness = Line("lateness", UNSURE, reason="too_few_values")
    if len(own) >= 5:
        skew = offset if offset is not None and abs(offset) > limits.clock_s else 0.0
        mid, p95 = round(_pct(own, 0.5) - skew, 1), round(_pct(own, 0.95) - skew, 1)
        lateness = Line("lateness", PASS if p95 <= limits.late_p95_s else FAIL, mid, p95,
                        cause=None if p95 <= limits.late_p95_s else "slow_upload")
    share = Line("read_share", UNSURE, reason="not_reported")
    if obs.reading is not None:
        cuts = [(max(a, start), min(b, end)) for a, b in pulled]
        total = (end - start).total_seconds() - _seconds(cuts, start, end)
        grace = timedelta(seconds=60)                               # the newest heartbeat is not in yet
        read = [(a, b + grace) for a, b in obs.reading]
        covered = _seconds(read, start, end) - sum(_seconds(read, a, b) for a, b in cuts if b > a)
        unread = sum(_seconds([g], start, end) - sum(_seconds([g], a, b) for a, b in cuts if b > a) for g in obs.gaps)
        got = max(0.0, covered - unread) / total if total > 0 else 0.0
        ok = got >= limits.read_share
        share = Line("read_share", PASS if ok else FAIL, round(limits.read_share * 100, 1), round(got * 100, 1),
                     cause=None if ok else "not_reading")

    lines = [seen_line, extra, parts, outage, clock, lateness, share]
    if short:                                                       # too little seen to pass; a failure still shows
        for x in lines:
            if x.verdict == PASS:
                x.verdict, x.reason = UNSURE, "too_short"
    verdicts = {x.verdict for x in lines}
    overall = FAIL if FAIL in verdicts else UNSURE if UNSURE in verdicts else PASS
    return Result(overall, lines, pairs)


__all__ = ["DEFAULT_MINUTES", "FAIL", "Limits", "Line", "MAX_MINUTES", "MIN_MINUTES", "NOT_TRIED", "Observed", "PASS",
           "Result", "StopPair", "Tap", "UNSURE", "judge", "limits_for", "seen_stops", "standing"]
