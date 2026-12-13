"""One simulated packaging line and its ground truth. Pure: no network, no clock, same seed -> same shift.

The line alternates between running and stopped. A stop is faulted (a fault code), stopped (an operator or
material reason), starved or blocked (the PLC says "idle"; there is no code). Good and reject counters run
while the line runs. Alarms are raised by faults, and a scenario can add more (a flood, a stuck alarm).

`GroundTruth` is what really happened, with true UTC timestamps. `timeline()` is what the PLC would publish
(state changes, counter ticks, alarm count changes), in order, so every protocol server plays the same story.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

UTC = timezone.utc
DEFAULT_START = datetime(2026, 3, 10, 6, 0, 20, tzinfo=UTC)   # off the hour: readings exactly on an hour edge fall between two KPI periods

# PLC state codes, as the example OPC UA test server uses them: 0 stopped, 1 running, 2 idle, 3 faulted.
PLC_CODE = {"running": 1, "stopped": 0, "starved": 2, "blocked": 2, "faulted": 3}
API_STATE = {"running": "running", "stopped": "stopped", "starved": "idle", "blocked": "idle", "faulted": "faulted"}

# (state, code, text, weight)
STOP_KINDS: tuple[tuple[str, Optional[str], str, float], ...] = (
    ("faulted", "F12", "Jam at infeed", 0.30),
    ("faulted", "F07", "Low air pressure", 0.15),
    ("faulted", "F21", "Motor overload", 0.10),
    ("stopped", "S01", "Operator break", 0.10),
    ("stopped", "S02", "Waiting for material", 0.10),
    ("starved", None, "Starved", 0.15),
    ("blocked", None, "Blocked", 0.10),
)
REASON_TEXT = {code: text for _, code, text, _ in STOP_KINDS if code}


@dataclass(frozen=True)
class LineSpec:
    seed: int = 1
    hours: float = 8.0
    start: datetime = DEFAULT_START
    rate_per_min: float = 100.0
    reject_rate: float = 0.02
    tick_minutes: float = 4.0            # a counter reading at least this often (keeps the health gap rule quiet)
    mean_run_minutes: float = 25.0
    min_run_minutes: float = 4.0
    min_stop_seconds: float = 150.0
    max_stop_minutes: float = 18.0


@dataclass(frozen=True)
class Segment:
    start: datetime
    end: datetime
    state: str                           # running | stopped | faulted | starved | blocked
    reason_code: Optional[str] = None
    reason_text: Optional[str] = None

    @property
    def seconds(self) -> float:
        return (self.end - self.start).total_seconds()

    @property
    def is_stop(self) -> bool:
        return self.state != "running"

    @property
    def api_state(self) -> str:
        return API_STATE[self.state]


@dataclass(frozen=True)
class Alarm:
    code: str
    raised: datetime
    cleared: Optional[datetime] = None   # None: still active at the end of the shift (a stuck alarm)


@dataclass(frozen=True)
class SimEvent:
    ts: datetime
    kind: str                            # state | count | alarm
    state_code: Optional[int] = None
    fault_code: Optional[str] = None     # state events: the code to publish with the state ("" = none)
    good: Optional[int] = None
    reject: Optional[int] = None
    alarms_active: Optional[int] = None


@dataclass(frozen=True)
class GroundTruth:
    spec: LineSpec
    segments: tuple[Segment, ...]
    alarms: tuple[Alarm, ...] = ()
    events: tuple[SimEvent, ...] = field(default=(), repr=False)

    @property
    def start(self) -> datetime:
        return self.spec.start

    @property
    def end(self) -> datetime:
        return self.spec.start + timedelta(hours=self.spec.hours)

    @property
    def stops(self) -> tuple[Segment, ...]:
        return tuple(s for s in self.segments if s.is_stop)

    def state_at(self, t: datetime) -> Segment:
        for s in self.segments:
            if s.start <= t < s.end:
                return s
        return self.segments[-1]

    def run_seconds(self, until: datetime) -> float:
        total = 0.0
        for s in self.segments:
            if s.state == "running" and s.start < until:
                total += (min(s.end, until) - s.start).total_seconds()
        return total

    def counts_at(self, t: datetime) -> tuple[int, int]:
        parts = self.run_seconds(t) * self.spec.rate_per_min / 60.0
        return int(parts * (1 - self.spec.reject_rate)), int(parts * self.spec.reject_rate)

    @property
    def totals(self) -> dict[str, int]:
        good, reject = self.counts_at(self.end)
        return {"good": good, "reject": reject}

    @property
    def availability(self) -> float:
        return self.run_seconds(self.end) / (self.end - self.start).total_seconds()

    def alarms_active_at(self, t: datetime) -> int:
        return sum(1 for a in self.alarms if a.raised <= t and (a.cleared is None or t < a.cleared))

    def to_json(self) -> dict:
        iso = lambda d: d.isoformat().replace("+00:00", "Z")  # noqa: E731
        return {
            "seed": self.spec.seed, "start": iso(self.start), "end": iso(self.end),
            "availability": round(self.availability, 6), "totals": self.totals,
            "stops": [{"start": iso(s.start), "end": iso(s.end), "state": s.state, "reason_code": s.reason_code,
                       "reason_text": s.reason_text} for s in self.stops],
            "alarms": [{"code": a.code, "raised": iso(a.raised), "cleared": iso(a.cleared) if a.cleared else None}
                       for a in self.alarms],
        }


def _pick_kind(rng: random.Random) -> tuple[str, Optional[str], str]:
    r, acc = rng.random() * sum(k[3] for k in STOP_KINDS), 0.0
    for state, code, text, w in STOP_KINDS:
        acc += w
        if r <= acc:
            return state, code, text
    return STOP_KINDS[0][:3]


def _segments(spec: LineSpec) -> list[Segment]:
    rng = random.Random(spec.seed)
    end = spec.start + timedelta(hours=spec.hours)
    t, out = spec.start, []
    while t < end:
        run = min(max(rng.expovariate(1 / spec.mean_run_minutes), spec.min_run_minutes), 90.0)
        run_end = min(t + timedelta(seconds=round(run * 60)), end)
        out.append(Segment(t, run_end, "running"))
        t = run_end
        if t >= end:
            break
        state, code, text = _pick_kind(rng)
        dur = min(max(rng.expovariate(1 / 6.0) * 60, spec.min_stop_seconds), spec.max_stop_minutes * 60)
        stop_end = min(t + timedelta(seconds=round(dur)), end)
        if (end - stop_end).total_seconds() < spec.min_run_minutes * 60:   # no sliver of running time at the end
            stop_end = end
        out.append(Segment(t, stop_end, state, code, text))
        t = stop_end
    return out


def simulate(spec: LineSpec = LineSpec(), *, extra_alarms: Iterable[Alarm] = ()) -> GroundTruth:
    """The shift, its ground truth and the event timeline the PLC would publish."""
    segs = _segments(spec)
    alarms = [Alarm(s.reason_code, s.start, s.end) for s in segs if s.state == "faulted"] + list(extra_alarms)
    gt = GroundTruth(spec=spec, segments=tuple(segs), alarms=tuple(sorted(alarms, key=lambda a: a.raised)))
    return GroundTruth(spec=spec, segments=gt.segments, alarms=gt.alarms, events=tuple(_timeline(gt)))


def _timeline(gt: GroundTruth) -> list[SimEvent]:
    spec, ev = gt.spec, []
    ev.append(SimEvent(gt.start, "count", good=0, reject=0))
    for s in gt.segments:
        ev.append(SimEvent(s.start, "state", state_code=PLC_CODE[s.state], fault_code=s.reason_code or ""))
    # counter ticks: on a fixed grid and at every change, so counts never lag a state by more than one tick
    grid = gt.start
    while grid < gt.end:
        grid += timedelta(minutes=spec.tick_minutes)
        if grid <= gt.end:
            ev.append(SimEvent(grid, "count", good=gt.counts_at(grid)[0], reject=gt.counts_at(grid)[1]))
    for s in gt.segments:
        ev.append(SimEvent(s.end, "count", good=gt.counts_at(s.end)[0], reject=gt.counts_at(s.end)[1]))
    # alarm count changes
    edges = sorted({a.raised for a in gt.alarms} | {a.cleared for a in gt.alarms if a.cleared})
    for t in edges:
        ev.append(SimEvent(t, "alarm", alarms_active=gt.alarms_active_at(t)))
    order = {"state": 0, "alarm": 1, "count": 2}
    clean, seen = [], set()
    for e in sorted(ev, key=lambda e: (e.ts, order[e.kind])):
        key = (e.ts, e.kind, e.state_code, e.fault_code, e.good, e.alarms_active)
        if key not in seen:
            seen.add(key)
            clean.append(e)
    return clean


__all__ = ["API_STATE", "Alarm", "DEFAULT_START", "GroundTruth", "LineSpec", "PLC_CODE", "REASON_TEXT", "STOP_KINDS",
           "Segment", "SimEvent", "simulate"]
