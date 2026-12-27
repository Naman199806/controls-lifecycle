"""What the simulated plant did, from its own publish log, and the exact comparison with what the product shows.

Pure: no network, no clock. The log holds every value the plant published, with the time the plant stamped on it (the
plant whose clock is off stamps its own time). The only thing that takes time or parts out of the truth is a gap the
product itself shows. The tolerances are rounding, never slack.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Optional

Window = tuple[datetime, datetime]

RUNNING, STOPPED, IDLE, FAULTED = 1, 0, 2, 3
ACTIVE = (RUNNING, STOPPED, FAULTED)                 # working or down for its own reasons (not waiting for product)
MS = timedelta(milliseconds=1)


@dataclass(frozen=True)
class Reading:
    conn: str                                        # which connection carries it
    machine: str
    role: str                                        # run_state | good_count | reject_count | fault_code
    address: str
    ts: datetime
    value: Any


@dataclass(frozen=True)
class MachineTruth:
    good: int
    reject: int
    stops: int
    down_minutes: float
    observed_minutes: float
    availability: Optional[float]
    performance: Optional[float]
    quality: Optional[float]
    oee: Optional[float]


@dataclass(frozen=True)
class Check:
    what: str
    ok: bool
    truth: Any
    shown: Any

    def to_json(self) -> dict[str, Any]:
        return {"what": self.what, "ok": self.ok, "the plant": self.truth, "the product": self.shown}


def merged(gaps: Iterable[Window]) -> list[Window]:
    out: list[Window] = []
    for a, b in sorted(g for g in gaps if g[1] > g[0]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def outside(a: datetime, b: datetime, gaps: Sequence[Window]) -> list[Window]:
    """The parts of [a, b) no gap covers."""
    out = []
    for ga, gb in merged(gaps):
        if gb <= a or ga >= b:
            continue
        if ga > a:
            out.append((a, ga))
        a = max(a, gb)
    if b > a:
        out.append((a, b))
    return out


def _of(log: Iterable[Reading], role: str) -> list[Reading]:
    return sorted((r for r in log if r.role == role), key=lambda r: r.ts)


def _segments(states: Sequence[Reading], until: datetime) -> list[tuple[int, datetime, datetime]]:
    """(state, start, end): a state holds until the next different one."""
    out: list[tuple[int, datetime, datetime]] = []
    for r in states:
        if r.ts >= until:
            break
        if out and out[-1][0] == r.value:
            continue
        if out:
            out[-1] = (out[-1][0], out[-1][1], r.ts)
        out.append((r.value, r.ts, until))
    return out


def _parts(readings: Sequence[Reading], since: datetime, until: datetime, gaps: Sequence[Window]) -> int:
    mine = [r for r in readings if since - MS <= r.ts <= until]
    return sum(int(b.value - a.value) for a, b in zip(mine, mine[1:])
               if not any(a.ts < ge and b.ts > gs for gs, ge in gaps))


def _seconds(a: datetime, b: datetime) -> int:
    return int(b.timestamp()) - int(a.timestamp())


def machine(log: Sequence[Reading], *, since: datetime, until: datetime, gaps: Sequence[Window],
            ideal_cycle_s: float) -> MachineTruth:
    """One machine's numbers over [since, until): since is the first reading the product has of it. Time is in whole
    seconds, the resolution the product's KPIs are defined in (rules/kpi.py); counts use the exact times."""
    observed = sum(_seconds(a, b) for a, b in outside(since, until, gaps))
    pieces = [(x, y) for state, a, b in _segments(_of(log, "run_state"), until) if state != RUNNING
              for x, y in outside(max(a, since), b, gaps)]
    down = sum(_seconds(x, y) for x, y in pieces)
    ok = _parts(_of(log, "good_count"), since, until, gaps)
    bad = _parts(_of(log, "reject_count"), since, until, gaps)
    run, total = observed - down, ok + bad
    availability = run / observed if observed > 0 else None
    performance = ideal_cycle_s * total / run if run > 0 else None
    quality = ok / total if total else None
    oee = None if None in (availability, performance, quality) else availability * performance * quality
    return MachineTruth(ok, bad, len(pieces), down / 60, observed / 60, availability, performance, quality, oee)


def lost_outside_gaps(log: Sequence[Reading], stored: set[tuple[str, datetime]],
                      gaps: Mapping[str, Sequence[Window]]) -> list[Reading]:
    """Readings the plant published that the product does not hold and does not show as not read."""
    have: dict[str, list[datetime]] = {}
    for address, ts in stored:
        have.setdefault(address, []).append(ts)
    for v in have.values():
        v.sort()
    from bisect import bisect_left

    def held(r: Reading) -> bool:
        v = have.get(r.address, [])
        i = bisect_left(v, r.ts - MS)
        return i < len(v) and v[i] <= r.ts + MS

    return [r for r in log if not held(r) and not any(a - MS <= r.ts <= b + MS for a, b in gaps.get(r.conn, ()))]


def constraint(log: Sequence[Reading], at: datetime) -> Optional[str]:
    """The line map's rule (active-period method) on a fresh page: of the machines working or down for their own
    reasons, the one whose current state is oldest. None with fewer than two machines known, or on a tie."""
    states: dict[str, list[Reading]] = {}
    for r in _of(log, "run_state"):
        states.setdefault(r.machine, []).append(r)
    current = {m: segs[-1] for m, mine in states.items() if (segs := _segments(mine, at))}
    if len(current) < 2:
        return None
    active = sorted((since, m) for m, (state, since, _end) in current.items() if state in ACTIVE)
    if not active or (len(active) > 1 and active[0][0] == active[1][0]):
        return None
    return active[0][1]


def compare(name: str, t: MachineTruth, shown: Mapping[str, Any]) -> list[Check]:
    """The product's KPI inputs and ratios for one machine against the truth. Counts are exact; minutes agree to the
    API's rounding (0.001 min, a few boundaries); ratios to 0.001."""
    def num(what: str, want: Any, got: Any, tol: float) -> Check:
        ok = (want is None and got is None) or (want is not None and got is not None and abs(want - got) <= tol)
        return Check(f"{name} {what}", ok, want if not isinstance(want, float) else round(want, 4),
                     got if not isinstance(got, float) else round(got, 4))

    return [num("good parts", t.good, shown.get("good_count"), 0),
            num("reject parts", t.reject, shown.get("scrap_count"), 0),
            num("downtime minutes", t.down_minutes, shown.get("unplanned_downtime_minutes"), 0.05),
            num("observed minutes", t.observed_minutes, shown.get("period_minutes"), 0.05),
            num("availability", t.availability, shown.get("availability"), 0.001),
            num("performance", t.performance, shown.get("performance"), 0.001),
            num("quality", t.quality, shown.get("quality"), 0.001),
            num("OEE", t.oee, shown.get("oee"), 0.001)]


def stops_in(log: Sequence[Reading], start: datetime, end: datetime, *, gaps: Mapping[str, Sequence[Window]] | Sequence,
             since: Mapping[str, datetime], until: Mapping[str, datetime], together: bool = False) -> tuple[int, float]:
    """Stops and stopped minutes of every machine inside [start, end): what a handover or a weekly review counts.
    ``gaps``, ``since`` and ``until`` are per machine."""
    count, stopped = 0, []
    for m, first in since.items():
        mine = _of((r for r in log if r.machine == m), "run_state")
        blind = gaps.get(m, ()) if isinstance(gaps, Mapping) else gaps
        for state, a, b in _segments(mine, until[m]):
            if state == RUNNING:
                continue
            for x, y in outside(max(a, first, start), min(b, end), blind):
                count += 1
                stopped.append((x, y))
    # ``together``: time with any machine stopped (what the weekly review counts), else machine by machine.
    return count, sum((y - x).total_seconds() for x, y in (merged(stopped) if together else stopped)) / 60
