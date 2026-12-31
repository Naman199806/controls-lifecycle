"""Live plant signals -> run / stop events -> OEE, downtime by reason, MTBF / MTTR (brief 113). Deterministic.

A live connection maps each machine's signals to one of five roles:

    run_state     a state tag / topic / column: running, stopped, faulted or idle (a `StateRule` reads the value)
    good_count    a counter of good parts (cumulative, as PLCs keep them; a drop means it was reset)
    reject_count  a counter of rejected parts
    fault_code    the machine's current fault / stop reason code ("" or 0 = none)
    speed         the current speed (shown for information; it does not change OEE)

Rules, in plain words:

* Events. A machine's state changes when its state signal reads a different state; a repeat is not a change and
  a value the rule table does not name keeps the previous state (counted as a warning). Before the first
  state signal the state is unknown, so no event is made; a signal before the window gives the state at its
  start. A stop (stopped / faulted / idle) takes as reason the newest non-empty fault code read at or before the
  change, else the first one read up to `REASON_GRACE` later (PLCs often write the code a scan after the state).
  A reason code in the machine's `planned_codes` (changeover, CIP ...) makes the stop planned. Idle (starved or
  blocked) is an unplanned stop.
* Counts. The difference between two readings of a counter is the parts made between them; a reading lower than
  the one before means the counter was reset, and the new value is the count since the reset. The parts go to
  the period in which the later reading falls (start exclusive, end inclusive).
* Wraps (brief 382). A lower reading is a wrap, not a reset, when the one before it was within `NEAR_LIMIT` of a
  known limit (`LIMITS`, narrowed by the data type the source reports) and the parts that gives (up to the limit,
  one to start again, then the new reading) fit what the machine can make in that time at its ideal cycle
  (`SPEED_MARGIN`, `SPEED_SLACK`). A signed counter starts again at its negative end. Anything else is a reset,
  also when it cannot be told (no ideal cycle). A limit a person set, or "reset by hand", wins.
* Periods. The window is split on the hour and on shift edges; with a shift calendar only shift time is in a
  period, so time between shifts is planned (not scheduled) and never a loss. Planned breaks are line-wide
  planned stops.
* Gaps (brief 336). A stretch the collector could not read is neither running nor stopped: it is cut out of
  every event and period, and the parts counted across it are not counted in them.
* Parts made while not read (brief 383). Those parts are kept for what they are: how many, on which machine, from when
  reading stopped to the first reading after. They are never spread over hours. They belong to a shift, a day or a run
  only when that stretch lies wholly inside it; one that crosses its edge is named beside it and added to neither side.
  A reset inside the stretch hides the parts before it, so the count is "at least". Availability, performance, quality
  and OEE are of the time that was read and never include them.
* KPIs. Periods and stops go to `rules.kpi` unchanged, so OEE, availability, performance, quality, the loss
  Pareto and MTBF / MTTR follow the same definitions (and source) as file imports. Every event lists the raw
  signals it came from (`refs`), and every period the counter readings that gave its counts.

No LLM, no randomness, no network: inputs are sorted before use, so the same signals always give the same numbers.
These are production KPIs: they never say a part is compatible or safe to install.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from uuid import UUID
from typing import Any, Iterable, Literal, Mapping, Optional, Protocol, Sequence

from pydantic import BaseModel, ConfigDict

from . import kpi
from .shift import ShiftWindow

Role = Literal["run_state", "good_count", "reject_count", "fault_code", "speed"]
State = Literal["running", "stopped", "faulted", "idle"]
ROLES: tuple[str, ...] = ("run_state", "good_count", "reject_count", "fault_code", "speed")
STOP_STATES = frozenset({"stopped", "faulted", "idle"})
REASON_GRACE = timedelta(seconds=5)
IDLE_TEXT = "Idle (starved or blocked)"
SOURCE = ("Event and counter rules: brief 113 (rules.signals). KPI definitions: " + kpi.KPI_SOURCE)

STALE_AFTER = timedelta(minutes=10)
GAP_AFTER = timedelta(minutes=5)
DRIFT_LIMIT_SECONDS = 60.0


# ---- inputs ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class Signal:
    """One raw value read from the plant, already mapped to a machine and role."""
    machine_id: str
    role: str
    ts: datetime
    value: Any
    ref: str = ""            # provenance: connection, address and time of the raw value

    def _key(self):
        return (self.ts, self.machine_id, self.role, self.ref, str(self.value))


def _norm(v: Any) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip().lower()


@dataclass(frozen=True)
class StateRule:
    """Which raw values mean which state. Values compare as trimmed lower-case text (True = 1, 2.0 = 2)."""
    running: tuple[Any, ...] = ("1", "true", "run", "running", "producing", "auto", "execute")
    stopped: tuple[Any, ...] = ("0", "false", "stop", "stopped", "off", "manual")
    faulted: tuple[Any, ...] = ("3", "fault", "faulted", "alarm", "error", "aborted", "held")
    idle: tuple[Any, ...] = ("2", "idle", "starved", "blocked", "waiting", "suspended")
    _table: dict = field(default_factory=dict, compare=False, repr=False)

    def __post_init__(self) -> None:
        table: dict[str, str] = {}
        for state in ("running", "stopped", "faulted", "idle"):
            for v in getattr(self, state):
                k = _norm(v)
                if k in table and table[k] != state:
                    raise ValueError(f"the value {v!r} is listed for more than one state")
                table[k] = state
        object.__setattr__(self, "_table", table)

    def classify(self, value: Any) -> Optional[str]:
        if value is None:
            return None
        return self._table.get(_norm(value))


DEFAULT_STATE_RULE = StateRule()


# ---- counters that start again (brief 382) ---------------------------------------------------

LIMITS = (999, 9_999, 32_767, 65_535, 99_999, 999_999, 2_147_483_647, 4_294_967_295)
NEAR_LIMIT = 0.10          # the last reading was within this share of the limit
SPEED_MARGIN = 1.25        # parts may run this much over what the ideal cycle gives in the time between two readings,
SPEED_SLACK = 2            # plus this many (readings are not taken on the exact instant)
# the names OPC UA servers and PLCs give their integer types -> (highest value, signed)
_TYPES = {
    **dict.fromkeys(("int16", "int", "word [signed]", "i16"), (32_767, True)),
    **dict.fromkeys(("uint16", "uint", "word", "u16"), (65_535, False)),
    **dict.fromkeys(("int32", "dint", "counter", "i32"), (2_147_483_647, True)),
    **dict.fromkeys(("uint32", "udint", "dword", "u32"), (4_294_967_295, False)),
}


@dataclass(frozen=True)
class CounterRule:
    """What is known about one counter: the data type its source reports, and what a person set."""
    data_type: Optional[str] = None
    limit: Optional[int] = None          # "starts again after N", set by a person
    reset_by_hand: bool = False          # "it is reset by hand": every drop is a reset


PLAIN_COUNTER = CounterRule()


@dataclass(frozen=True)
class CounterStep:
    """The parts between two readings, and why. `why` is set on a reset: by_hand, not_near, no_speed or too_fast."""
    kind: Literal["count", "wrap", "reset"]
    parts: float
    limit: Optional[int] = None
    why: Optional[str] = None


def counter_step(prev: float, cur: float, seconds: float, rule: CounterRule = PLAIN_COUNTER,
                 ideal_cycle_seconds: Optional[float] = None) -> CounterStep:
    """One step of a counter from `prev` to `cur`, `seconds` apart (see the module rules)."""
    top, signed = _TYPES.get((rule.data_type or "").strip().lower(), (None, None))
    possible = (None if not ideal_cycle_seconds
                else max(seconds, 0.0) / ideal_cycle_seconds * SPEED_MARGIN + SPEED_SLACK)
    since_reset = max(cur, 0.0)
    if cur >= prev:
        # a signed counter cleared by hand while negative would read as a huge run of parts
        if prev < 0 <= cur and possible is not None and cur - prev > possible:
            return CounterStep("reset", since_reset, why="too_fast")
        return CounterStep("count", cur - prev)
    if rule.reset_by_hand:
        return CounterStep("reset", since_reset, why="by_hand")
    if rule.limit is not None:
        limits: tuple[int, ...] = (rule.limit,)
    else:
        limits = tuple(x for x in LIMITS if top is None or x <= top)
    near: list[tuple[float, int]] = []
    for limit in limits:
        if prev > limit or cur > limit:
            continue
        if rule.limit is None and limit - prev > limit * NEAR_LIMIT:
            continue
        if cur >= 0:
            near.append((limit - prev + 1 + cur, limit))
        elif signed is not False and limit in (32_767, 2_147_483_647, rule.limit) and cur >= -limit - 1:
            near.append((cur - prev + 2 * (limit + 1), limit))
    if not near:
        return CounterStep("reset", since_reset, why="not_near")
    parts, limit = min(near)
    if possible is None:
        if rule.limit is None:
            return CounterStep("reset", since_reset, limit=limit, why="no_speed")
    elif parts > possible:
        return CounterStep("reset", since_reset, limit=limit, why="too_fast")
    return CounterStep("wrap", parts, limit=limit)


def wraps_seen(drops: Iterable[tuple[float, datetime, float, datetime]], rule: CounterRule,
               ideal_cycle_seconds: Optional[float]) -> tuple[Optional[int], int, Optional[datetime]]:
    """Of the places a counter went down (value before, its time, value, its time): the limit found, how many times
    it started again there, and when it last did."""
    seen: dict[int, list[datetime]] = defaultdict(list)
    for prev, prev_ts, cur, ts in drops:
        got = counter_step(prev, cur, (ts - prev_ts).total_seconds(), rule, ideal_cycle_seconds)
        if got.kind == "wrap":
            seen[got.limit].append(ts)
    if not seen:
        return None, 0, None
    limit = max(seen, key=lambda x: (len(seen[x]), x))
    return limit, len(seen[limit]), max(seen[limit])


@dataclass(frozen=True)
class MachineConfig:
    machine_id: str
    line_id: Optional[str] = None
    ideal_cycle_seconds: Optional[float] = None
    state_rule: StateRule = DEFAULT_STATE_RULE
    reasons: Mapping[str, str] = field(default_factory=dict)          # fault code -> text
    planned_codes: frozenset[str] = frozenset()                         # codes that mean a planned stop
    good_counter: CounterRule = PLAIN_COUNTER
    reject_counter: CounterRule = PLAIN_COUNTER


# ---- outputs --------------------------------------------------------------------------------

class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


def _min(seconds: float) -> float:
    m = seconds / 60
    return int(m) if m == int(m) else round(m, 3)


class RunEvent(_Frozen):
    machine_id: str
    line_id: Optional[str]
    state: str
    start: datetime
    end: datetime
    reason_code: Optional[str]
    reason_text: Optional[str]
    planned: bool
    refs: list[str]

    @property
    def minutes(self) -> float:
        return _min((self.end - self.start).total_seconds())

    @property
    def is_stop(self) -> bool:
        return self.state in STOP_STATES


class CountPeriod(_Frozen):
    machine_id: str
    line_id: Optional[str]
    shift: Optional[str]
    start: datetime
    end: datetime
    good: int
    reject: int
    ideal_cycle_seconds: Optional[float]
    resets: int
    skipped: int
    wraps: int = 0                # times a counter started again at its limit
    refs: list[str]               # good counter readings that gave the count (first, last)
    reject_refs: list[str]


class MachineKpi(_Frozen):
    machine_id: str
    oee: kpi.Oee
    downtime_by_reason: list[kpi.ParetoRow]
    reliability: Optional[kpi.Reliability]
    avg_speed: Optional[float]
    events: int
    counted: bool                 # False: no counter mapped, only availability is known


class SignalReport(_Frozen):
    start: datetime
    end: datetime
    events: list[RunEvent]
    counts: list[CountPeriod]
    machines: list[MachineKpi]
    line: kpi.Oee
    by_period: list[kpi.Oee]
    warnings: list[str]
    source: str = SOURCE


# ---- events ---------------------------------------------------------------------------------

def _by_machine(signals: Iterable[Signal], role: str) -> dict[str, list[Signal]]:
    out: dict[str, list[Signal]] = defaultdict(list)
    for s in signals:
        if s.role == role:
            out[s.machine_id].append(s)
    for v in out.values():
        v.sort(key=Signal._key)
    return out


def _code(v: Any) -> Optional[str]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, float):
        if not math.isfinite(v):
            return None
        v = int(v) if v.is_integer() else v
    text = str(v).strip()
    return None if text in ("", "0") else text[:100]


def _reason(codes: list[Signal], at: datetime) -> tuple[Optional[str], Optional[Signal]]:
    newest: Optional[Signal] = None
    for c in codes:
        if c.ts <= at:
            newest = c
        else:
            break
    if newest is not None and _code(newest.value):
        return _code(newest.value), newest
    for c in codes:
        if at < c.ts <= at + REASON_GRACE and _code(c.value):
            return _code(c.value), c
    return None, None


def _events(signals: Sequence[Signal], machines: Sequence[MachineConfig], start: datetime,
            end: datetime) -> tuple[list[RunEvent], int]:
    states = _by_machine(signals, "run_state")
    codes = _by_machine(signals, "fault_code")
    out: list[RunEvent] = []
    unknown = 0
    for m in sorted(machines, key=lambda m: m.machine_id):
        cur: Optional[tuple[str, datetime, Signal]] = None

        def emit(until: datetime) -> None:
            assert cur is not None
            state, since, sig = cur
            a = max(since, start)
            if until <= a:
                return
            code = text = None
            planned = False
            refs = [sig.ref]
            if state in STOP_STATES:
                code, csig = _reason(codes.get(m.machine_id, []), since)
                if code:
                    text = m.reasons.get(code)
                    planned = code in m.planned_codes
                    refs.append(csig.ref if csig else "")
                elif state == "idle":
                    text = IDLE_TEXT
            out.append(RunEvent(machine_id=m.machine_id, line_id=m.line_id, state=state, start=a, end=until,
                                reason_code=code, reason_text=text, planned=planned, refs=refs))

        for s in states.get(m.machine_id, []):
            if s.ts >= end:
                break
            state = m.state_rule.classify(s.value)
            if state is None:
                unknown += 1
                continue
            if cur is not None and cur[0] == state:
                continue
            if cur is not None and s.ts > start:
                emit(s.ts)
            cur = (state, s.ts, s)
        if cur is not None:
            emit(end)
    return out, unknown


def build_events(signals: Sequence[Signal], machines: Sequence[MachineConfig], *, start: datetime,
                 end: datetime) -> list[RunEvent]:
    """Run / stop events of each machine in [start, end), oldest first per machine (see the module rules)."""
    if end <= start:
        raise ValueError("the window end must be after its start")
    return _events(signals, machines, start, end)[0]


def to_stops(events: Sequence[RunEvent], machines: Sequence[MachineConfig] = ()) -> list[kpi.Stop]:
    """The stop events as `rules.kpi.Stop`s (planned or not), each with its raw-signal refs."""
    return [kpi.Stop(line_id=e.line_id, machine_id=e.machine_id, start=e.start, end=e.end, planned=e.planned,
                     reason_code=e.reason_code, reason_text=e.reason_text, ref="; ".join(r for r in e.refs if r))
            for e in events if e.is_stop]


# ---- periods and counts -----------------------------------------------------------------------

def _hours(a: datetime, b: datetime) -> list[tuple[datetime, datetime]]:
    out = []
    cur = a
    while cur < b:
        nxt = cur.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        out.append((cur, min(nxt, b)))
        cur = min(nxt, b)
    return out


def split_periods(start: datetime, end: datetime, *, shifts: Optional[Sequence[ShiftWindow]] = None
                  ) -> list[tuple[datetime, datetime, Optional[str]]]:
    """[start, end) cut on the hour and on shift edges. With shifts, only time inside a shift is kept."""
    if end <= start:
        raise ValueError("the window end must be after its start")
    if shifts is None:
        return [(a, b, None) for a, b in _hours(start, end)]
    out = []
    for w in sorted(shifts, key=lambda w: (w.start, w.name)):
        a, b = max(w.start, start), min(w.end, end)
        if b > a:
            out.extend((x, y, w.name) for x, y in _hours(a, b))
    return out


def _merged(gaps: Sequence[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    out: list[tuple[datetime, datetime]] = []
    for a, b in sorted(g for g in gaps if g[1] > g[0]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def without_gaps(start: datetime, end: datetime,
                 gaps: Sequence[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    """The parts of [start, end) that lie outside every gap."""
    out = []
    for a, b in _merged(gaps):
        if b <= start or a >= end:
            continue
        if a > start:
            out.append((start, a))
        start = max(start, b)
    if end > start:
        out.append((start, end))
    return out


def _number(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    try:
        f = float(str(v).strip())
    except ValueError:
        return None
    return f if math.isfinite(f) else None


def _deltas(readings: list[Signal], rule: CounterRule = PLAIN_COUNTER, ideal: Optional[float] = None
            ) -> tuple[list[tuple[datetime, float, Signal, Signal, CounterStep]], int, int]:
    """(ts, parts, previous reading, this reading, the step) for each step; resets and skipped (non-numeric) counted."""
    out = []
    resets = skipped = 0
    prev: Optional[tuple[float, Signal]] = None
    for s in readings:
        v = _number(s.value)
        if v is None:
            skipped += 1
            continue
        if prev is not None:
            step = counter_step(prev[0], v, (s.ts - prev[1].ts).total_seconds(), rule, ideal)
            resets += step.kind == "reset"
            out.append((s.ts, step.parts, prev[1], s, step))
        prev = (v, s)
    return out, resets, skipped


def unread_from(before: datetime, after: datetime, gaps: Sequence[tuple[datetime, datetime]]) -> Optional[datetime]:
    """Since when the parts between two counter readings were not read, or None when the stretch was read. Until reading
    stopped the counter was seen not to change, so it is never earlier than the first gap between the two."""
    cut = next((gs for gs, ge in _merged(gaps) if before < ge and after > gs), None)
    return None if cut is None else max(before, cut)


class UnreadParts(_Frozen):
    machine_id: str
    role: Literal["good", "reject"]
    start: datetime          # reading stopped
    end: datetime            # the first reading after
    parts: int
    at_least: bool = False   # a reset inside: the parts before it are not known


def unread_parts(signals: Sequence[Signal], machines: Sequence[MachineConfig],
                 gaps: Sequence[tuple[datetime, datetime]]) -> list[UnreadParts]:
    """What each counter moved across a stretch that was not read: what `count_periods` leaves out."""
    cuts = _merged(gaps)
    if not cuts:
        return []
    found = {"good": _by_machine(signals, "good_count"), "reject": _by_machine(signals, "reject_count")}
    out: list[UnreadParts] = []
    for m in sorted(machines, key=lambda m: m.machine_id):
        for role, counter in (("good", m.good_counter), ("reject", m.reject_counter)):
            for ts, parts, prev, _now, step in _deltas(found[role].get(m.machine_id, []), counter,
                                                      m.ideal_cycle_seconds)[0]:
                since = unread_from(prev.ts, ts, cuts)
                n, reset = int(round(parts)), step.kind == "reset"
                if since is not None and (n > 0 or reset):
                    out.append(UnreadParts(machine_id=m.machine_id, role=role, start=since, end=ts, parts=max(n, 0),
                                           at_least=reset))
    return out


class UnreadRow(Protocol):
    """A stored stretch of parts made while not read."""
    start: datetime
    end: datetime
    good: int
    reject: int
    at_least: bool


def _stretches(found: Iterable[UnreadRow]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in sorted(found, key=lambda r: (r.start, r.end)):
        last = out[-1] if out else None
        if last is not None and r.start < last["end"]:          # the same outage on another machine or counter
            last["end"] = max(last["end"], r.end)
            last["good"] += r.good
            last["reject"] += r.reject
            last["at_least"] |= r.at_least
        else:
            out.append({"start": r.start, "end": r.end, "good": r.good, "reject": r.reject, "at_least": r.at_least})
    return [{**x, "start": x["start"].isoformat(), "end": x["end"].isoformat()} for x in out]


def parts_not_read(found: Sequence[UnreadRow], windows: Sequence[tuple[datetime, datetime]]) -> Optional[dict[str, Any]]:
    """The parts not read of a time: one window (a shift, a day, a run), or several of one kind (a shift's days).
    `good` / `reject` are those of the stretches lying wholly inside a window; `across` are the ones that cross an edge
    and belong to neither side. None when there are none. Plain JSON, so a signed or frozen report can keep it."""
    inside: list[UnreadRow] = []
    across: list[UnreadRow] = []
    for r in found:
        if any(a <= r.start and r.end <= b for a, b in windows):
            inside.append(r)
        elif any(r.start < b and r.end > a for a, b in windows):
            across.append(r)
    if not inside and not across:
        return None
    return {"good": sum(r.good for r in inside), "reject": sum(r.reject for r in inside),
            "at_least": any(r.at_least for r in inside), "stretches": _stretches(inside), "across": _stretches(across)}


def not_read_times(stretches: Sequence[Mapping[str, Any]]) -> str:
    """"17:00 to 17:12 UTC" for each stretch, the newest three."""
    def hm(v: str) -> str:
        return datetime.fromisoformat(v).astimezone(timezone.utc).strftime("%H:%M")

    said = [f"{hm(x['start'])} to {hm(x['end'])} UTC" for x in stretches]
    return ", ".join(said[-3:]) + (f" and {len(said) - 3} earlier" if len(said) > 3 else "")


def not_read_words(value: Optional[Mapping[str, Any]], key: str = "good") -> tuple[str, str]:
    """What to say after a number of parts that includes `value` (see `parts_not_read`): first about the parts in it,
    then about the ones across its edge. Empty when there is nothing to say."""
    if not value:
        return "", ""
    inside = across = ""
    if value["stretches"] and (value[key] or value["at_least"]):
        least = "at least " if value["at_least"] else ""
        inside = f", of which {least}{value[key]} while not read ({not_read_times(value['stretches'])})"
    more = sum(x[key] for x in value["across"])
    if value["across"] and (more or any(x["at_least"] for x in value["across"])):
        least = "at least " if any(x["at_least"] for x in value["across"]) else ""
        across = (f"; {least}{more} more made while not read ({not_read_times(value['across'])}) cross the edge of this "
                  "time and are in neither side of it")
    return inside, across


def count_periods(signals: Sequence[Signal], machines: Sequence[MachineConfig],
                  periods: Sequence[tuple[datetime, datetime, Optional[str]]],
                  gaps: Sequence[tuple[datetime, datetime]] = ()) -> list[CountPeriod]:
    """Good and reject parts per machine and period, from counter differences (see the module rules).
    Only machines with a counter signal get rows."""
    goods = _by_machine(signals, "good_count")
    rejects = _by_machine(signals, "reject_count")
    out: list[CountPeriod] = []
    for m in sorted(machines, key=lambda m: m.machine_id):
        if m.machine_id not in goods and m.machine_id not in rejects:
            continue
        g, g_resets, g_skip = _deltas(goods.get(m.machine_id, []), m.good_counter, m.ideal_cycle_seconds)
        r, r_resets, r_skip = _deltas(rejects.get(m.machine_id, []), m.reject_counter, m.ideal_cycle_seconds)
        wraps = sum(x[4].kind == "wrap" for x in (*g, *r))
        # parts made across a stretch that was not read are not put in any period (see unread_parts)
        cuts = _merged(gaps)
        g = [x for x in g if unread_from(x[2].ts, x[0], cuts) is None]
        r = [x for x in r if unread_from(x[2].ts, x[0], cuts) is None]
        first = True
        for a, b, label in periods:
            gi = [x for x in g if a < x[0] <= b]
            ri = [x for x in r if a < x[0] <= b]
            out.append(CountPeriod(
                machine_id=m.machine_id, line_id=m.line_id, shift=label, start=a, end=b,
                good=int(round(sum(x[1] for x in gi))), reject=int(round(sum(x[1] for x in ri))),
                ideal_cycle_seconds=m.ideal_cycle_seconds,
                resets=(g_resets + r_resets) if first else 0, skipped=(g_skip + r_skip) if first else 0, wraps=wraps if first else 0,
                refs=[gi[0][2].ref, gi[-1][3].ref] if gi else [],
                reject_refs=[ri[0][2].ref, ri[-1][3].ref] if ri else []))
            first = False
    return out


def to_periods(counts: Sequence[CountPeriod]) -> list[kpi.Period]:
    return [kpi.Period(line_id=c.line_id, machine_id=c.machine_id, shift=c.shift, start=c.start, end=c.end,
                       good=c.good, scrap=c.reject, ideal_cycle_seconds=c.ideal_cycle_seconds or 0.0,
                       ref="; ".join(c.refs + c.reject_refs)) for c in counts]


# ---- does it add up (brief 379) ---------------------------------------------------------------

class CounterReading(_Frozen):
    at: datetime
    value: int


class AddUpReason(_Frozen):
    """One thing that makes the parts counted differ from the counter's difference, and by how many parts."""
    kind: Literal["reset", "wrap", "not_read", "first_reading_late"]
    start: datetime
    end: datetime
    before: int
    after: int
    parts: int                    # counted minus difference, from this cause alone
    gave: Optional[int] = None    # the parts counted between the two readings (a wrap or a reset)
    limit: Optional[int] = None   # the limit it started again after, or was near
    why: Optional[str] = None     # why a drop was taken as a reset


class AddUp(_Frozen):
    first: Optional[CounterReading]      # the counter as read at the start of the period
    last: Optional[CounterReading]
    difference: Optional[int]
    counted: Optional[int]               # by the counting rule above, from the same readings
    not_read: int = 0                    # good parts of stretches not read that lie inside the period (brief 383)
    not_read_at_least: bool = False
    reasons: tuple[AddUpReason, ...] = ()


def add_up(readings: Sequence[Signal], start: datetime, end: datetime,
           gaps: Sequence[tuple[datetime, datetime]] = (), *, counter: CounterRule = PLAIN_COUNTER,
          ideal_cycle_seconds: Optional[float] = None) -> AddUp:
    """One counter over (start, end]: its reading at both ends, the difference, the parts the counting rule gives, and
    what lies between the two numbers: ``difference + sum(reason.parts) == counted + not_read``. Only reads."""
    ordered = sorted((s for s in readings if s.ts <= end and _number(s.value) is not None), key=Signal._key)
    before = [s for s in ordered if s.ts <= start]
    own = before[-1:] + [s for s in ordered if s.ts > start]
    if not own:
        return AddUp(first=None, last=None, difference=None, counted=None)

    def reading(s: Signal) -> CounterReading:
        return CounterReading(at=s.ts, value=int(round(_number(s.value))))

    first, last = reading(own[0]), reading(own[-1])
    reasons: list[AddUpReason] = []
    if not before:
        reasons.append(AddUpReason(kind="first_reading_late", start=start, end=first.at, before=first.value,
                                   after=first.value, parts=0))
    counted = unread = 0
    at_least = False
    for ts, parts, prev, now, step in _deltas(own, counter, ideal_cycle_seconds)[0]:
        a, b = reading(prev), reading(now)
        since = unread_from(prev.ts, ts, gaps)
        if since is None:
            counted += int(round(parts))
        elif since >= start:                       # wholly inside: its parts are the period's
            unread += int(round(parts))
            at_least = at_least or step.kind == "reset"
        else:                                      # across the edge: in neither period
            if b.value != a.value:
                reasons.append(AddUpReason(kind="not_read", start=since, end=ts, before=a.value, after=b.value,
                                           parts=a.value - b.value))
            continue
        if step.kind != "count":
            gave = int(round(parts))
            reasons.append(AddUpReason(kind=step.kind, start=prev.ts, end=ts, before=a.value, after=b.value,
                                       parts=gave - (b.value - a.value), gave=gave, limit=step.limit, why=step.why))
    return AddUp(first=first, last=last, difference=last.value - first.value, counted=counted, not_read=unread,
                 not_read_at_least=at_least, reasons=tuple(reasons))


# ---- report ---------------------------------------------------------------------------------

def _unknown_perf(o: kpi.Oee) -> kpi.Oee:
    return o.model_copy(update={"performance": None, "oee": None})


def report(signals: Sequence[Signal], machines: Sequence[MachineConfig], *, start: datetime, end: datetime,
           shifts: Optional[Sequence[ShiftWindow]] = None,
           planned: Sequence[tuple[datetime, datetime, str]] = (),
           gaps: Sequence[tuple[datetime, datetime]] = ()) -> SignalReport:
    """Events, counts and KPIs per machine and for the line in [start, end)."""
    if end <= start:
        raise ValueError("the window end must be after its start")
    sigs = sorted(signals, key=Signal._key)
    events, unknown = _events(sigs, machines, start, end)
    events = [e.model_copy(update={"start": a, "end": b}) for e in events for a, b in without_gaps(e.start, e.end, gaps)]
    windows = [(x, y, label) for a, b, label in split_periods(start, end, shifts=shifts)
               for x, y in without_gaps(a, b, gaps)]
    first_read: dict[str, datetime] = {}
    for s in sigs:                                  # nothing is known of a machine before its first reading
        if s.role in ("run_state", "good_count", "reject_count"):
            first_read.setdefault(s.machine_id, s.ts)

    def known(mid: str) -> list[tuple[datetime, datetime, Optional[str]]]:
        since = first_read.get(mid, start)
        return [(max(a, since), b, label) for a, b, label in windows if b > since]

    counts = [c for m in sorted(machines, key=lambda m: m.machine_id)
              for c in count_periods(sigs, [m], known(m.machine_id), gaps)]
    counted = {c.machine_id for c in counts}
    stops = to_stops(events, machines)
    line_id = next((m.line_id for m in machines if m.line_id), None)
    stops += [kpi.Stop(line_id=line_id, machine_id=None, start=a, end=b, planned=True, reason_code=None,
                       reason_text=label or "Planned break", ref="shift calendar") for a, b, label in planned]
    # machines with no counter still get periods (zero parts), so availability is known
    periods = to_periods(counts) + [
        kpi.Period(line_id=m.line_id, machine_id=m.machine_id, shift=label, start=a, end=b, good=0, scrap=0,
                   ideal_cycle_seconds=0.0, ref="no counter mapped")
        for m in machines if m.machine_id not in counted for a, b, label in known(m.machine_id)]
    speeds = _by_machine(sigs, "speed")
    warnings: list[str] = []
    out: list[MachineKpi] = []
    for m in sorted(machines, key=lambda m: m.machine_id):
        mp = [p for p in periods if p.machine_id == m.machine_id]
        ms = [s for s in stops if s.machine_id in (m.machine_id, None)]
        o = kpi.oee(mp, ms, key=m.machine_id)
        if m.machine_id not in counted:
            o = _unknown_perf(o)
            warnings.append(f"{m.machine_id}: no good-count signal mapped, so performance, quality and OEE are unknown")
        elif not m.ideal_cycle_seconds:
            o = _unknown_perf(o)
            warnings.append(f"{m.machine_id}: no ideal cycle time set, so performance and OEE are unknown")
        own = [s for s in stops if s.machine_id == m.machine_id]
        rel = kpi.reliability(own, basis_minutes=o.inputs.period_minutes, start=start, end=end)
        sp = [v for v in (_number(s.value) for s in speeds.get(m.machine_id, []) if start <= s.ts < end)
              if v is not None]
        out.append(MachineKpi(
            machine_id=m.machine_id, oee=o, downtime_by_reason=kpi.pareto(own, "reason", start=start, end=end),
            reliability=rel[0] if rel else None, avg_speed=sum(sp) / len(sp) if sp else None,
            events=sum(1 for e in events if e.machine_id == m.machine_id), counted=m.machine_id in counted))
    if unknown:
        warnings.append(f"{unknown} state value(s) matched no state in the rule table and were ignored")
    resets = sum(c.resets for c in counts)
    if resets:
        warnings.append(f"{resets} counter reset(s) seen: counted from zero after each reset")
    wraps = sum(c.wraps for c in counts)
    if wraps:
        warnings.append(f"{wraps} counter roll-over(s) seen: counted through the limit")
    line = kpi.oee(periods, stops, key="line")
    if not counted or any(not m.ideal_cycle_seconds for m in machines if m.machine_id in counted):
        line = _unknown_perf(line)        # a line OEE missing a machine's parts or ideal cycle would read low
    by_period = [kpi.oee([p for p in periods if a <= p.start < b], stops, key=a.isoformat())
                 for a, b, _l in windows]
    return SignalReport(start=start, end=end, events=events, counts=counts, machines=out, line=line,
                        by_period=by_period, warnings=warnings)


# ---- mapping suggestions ----------------------------------------------------------------------

class Suggestion(_Frozen):
    address: str
    role: str
    machine_id: Optional[str]
    why: str
    confirmed: bool = False       # a person confirms every mapping before it is used


_SPLIT = re.compile(r"[/\\.\-_:\s\[\]]+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_ROLE_WORDS: tuple[tuple[str, frozenset[str]], ...] = (
    ("reject_count", frozenset({"reject", "rejects", "rejected", "scrap", "bad", "ng", "nok", "defect", "defects"})),
    ("good_count", frozenset({"good", "produced", "output", "count", "counter", "parts", "pieces", "pcs", "total"})),
    ("fault_code", frozenset({"fault", "faults", "alarm", "alarms", "error", "err", "reason", "stopreason"})),
    ("speed", frozenset({"speed", "rate", "bpm", "ppm", "upm", "velocity"})),
    ("run_state", frozenset({"state", "status", "running", "run", "mode", "machinestate"})),
)


def _alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _leaf_words(address: str) -> list[str]:
    parts = [p for p in _SPLIT.split(address) if p]
    leaf = address
    for sep in ("/", "\\", "."):
        leaf = leaf.rsplit(sep, 1)[-1]
    words = [w.lower() for p in _SPLIT.split(leaf) if p for w in _CAMEL.split(p) if w]
    return words or [p.lower() for p in parts[-1:]]


def suggest_roles(addresses: Sequence[str], machines: Sequence[tuple[str, str]]) -> list[Suggestion]:
    """A role (and machine, when its name is in the path) for each address whose last name reads like one.
    Name matching only: a person confirms each suggestion before it is used."""
    named = sorted(((mid, _alnum(name)) for mid, name in machines if _alnum(name)), key=lambda x: (-len(x[1]), x[0]))
    out: list[Suggestion] = []
    for addr in sorted(set(addresses)):
        words = _leaf_words(addr)
        role = word = None
        for r, vocab in _ROLE_WORDS:
            hit = next((w for w in words if w in vocab), None)
            if hit:
                role, word = r, hit
                break
        if role is None:
            continue
        segs = {_alnum(p) for p in _SPLIT.split(addr) if p}
        machine = next((mid for mid, n in named if n in segs or any(n in s for s in segs)), None)
        why = f"name has {word!r}"
        if machine:
            why += " and a path part matches the machine name"
        out.append(Suggestion(address=addr, role=role, machine_id=machine, why=why))
    return out


# ---- health ---------------------------------------------------------------------------------

class Gap(_Frozen):
    address: str
    start: datetime
    end: datetime
    minutes: float


class Health(_Frozen):
    status: Literal["ok", "degraded", "down"]
    last_seen: Optional[datetime]
    stale: list[str]
    gaps: list[Gap]
    clock_drift_seconds: Optional[float]
    warnings: list[str]


def assess_health(*, last_seen: Mapping[str, datetime], timestamps: Mapping[str, Sequence[datetime]],
                  clock_drift_seconds: Optional[float], now: datetime, stale_after: timedelta = STALE_AFTER,
                  gap_after: timedelta = GAP_AFTER, drift_limit_seconds: float = DRIFT_LIMIT_SECONDS) -> Health:
    """Down: nothing at all within `stale_after`. Degraded: some tags stale, gaps in a tag's values longer
    than `gap_after`, or the collector clock off by more than `drift_limit_seconds`. Otherwise ok."""
    newest = max(last_seen.values()) if last_seen else None
    stale = sorted(a for a, ts in last_seen.items() if now - ts > stale_after)
    gaps: list[Gap] = []
    for addr in sorted(timestamps):
        ts = sorted(timestamps[addr])
        for a, b in zip(ts, ts[1:]):
            if b - a > gap_after:
                gaps.append(Gap(address=addr, start=a, end=b, minutes=_min((b - a).total_seconds())))
    warnings: list[str] = []
    drift_bad = clock_drift_seconds is not None and abs(clock_drift_seconds) > drift_limit_seconds
    if drift_bad:
        warnings.append(f"the collector clock is {clock_drift_seconds:.0f} s off the server clock: "
                        "check its time sync (NTP)")
    if stale:
        warnings.append(f"{len(stale)} signal(s) sent nothing for over {_min(stale_after.total_seconds())} min")
    if gaps:
        warnings.append(f"{len(gaps)} gap(s) longer than {_min(gap_after.total_seconds())} min in the values")
    if newest is None or now - newest > stale_after:
        status = "down"
    elif stale or gaps or drift_bad:
        status = "degraded"
    else:
        status = "ok"
    return Health(status=status, last_seen=newest, stale=stale, gaps=gaps,
                  clock_drift_seconds=clock_drift_seconds, warnings=warnings)


__all__ = [
    "DEFAULT_STATE_RULE", "Gap", "Health", "IDLE_TEXT", "MachineConfig", "MachineKpi", "REASON_GRACE", "ROLES",
    "RunEvent", "CountPeriod", "Signal", "SignalReport", "StateRule", "Suggestion", "assess_health",
    "build_events", "count_periods", "report", "AddUp", "AddUpReason", "CounterReading", "add_up", "split_periods", "suggest_roles", "to_periods", "to_stops",
    "without_gaps", "UnreadParts", "not_read_times", "not_read_words", "parts_not_read", "unread_from", "unread_parts", "CounterRule", "CounterStep", "LIMITS", "PLAIN_COUNTER", "counter_step", "wraps_seen",
]


def machine_configs(rows: Sequence[Any], line_id: Any) -> tuple[list["MachineConfig"], dict[str, tuple[str, str]]]:
    """Signal map rows (address, machine_id, role, params) -> machine configs and address -> (machine, role)."""
    by_machine: dict[UUID, dict[str, Any]] = {}
    addr: dict[str, tuple[str, str]] = {}
    for r in rows:
        mid = UUID(str(r.machine_id))
        cfg = by_machine.setdefault(mid, {})
        addr[r.address] = (str(mid), r.role)
        p = r.params or {}
        if r.role in ("good_count", "reject_count"):
            cfg["good_counter" if r.role == "good_count" else "reject_counter"] = CounterRule(
                data_type=getattr(r, "data_type", None), limit=getattr(r, "counter_limit", None),
                reset_by_hand=bool(getattr(r, "counter_reset_by_hand", False)))
        if r.role == "run_state" and any(p.get(k) for k in ("running", "stopped", "faulted", "idle")):
            cfg["state_rule"] = StateRule(**{k: tuple(p.get(k) or ()) for k in ("running", "stopped", "faulted",
                                                                                   "idle")})
        elif r.role == "good_count":
            cfg["ideal_cycle_seconds"] = float(p.get("ideal_cycle_seconds") or 0) or None
        elif r.role == "fault_code":
            cfg["reasons"] = {str(k): str(v) for k, v in (p.get("reasons") or {}).items()}
            cfg["planned_codes"] = frozenset(str(x) for x in (p.get("planned_codes") or ()))
    machines = [MachineConfig(machine_id=str(mid), line_id=str(line_id), **cfg) for mid, cfg in by_machine.items()]
    return machines, addr


def signals_from(raw: Sequence[Any], addr: dict[str, tuple[str, str]]) -> list["Signal"]:
    """Stored values (address, ts, value) of mapped addresses as Signals, each traced to its own address and time."""
    out = []
    for r in raw:
        m = addr.get(r.address)
        if m is not None:
            out.append(Signal(machine_id=m[0], role=m[1], ts=r.ts, value=r.value, ref=f"{r.address}@{r.ts.isoformat()}"))
    return out
