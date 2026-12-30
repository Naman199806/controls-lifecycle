"""Data quality checks (brief 214): is a mapped signal telling the truth, before anyone reads a KPI?

Fixed rules, no LLM, no network, no clock (the caller passes ``now``). Every finding names the rule that raised it
and carries a plain-words detail, since when, and where to fix it.

Per mapped signal (the roles of ``rules.signals``):

  frozen            a counter or speed that sent nothing for FROZEN_FACTOR x its usual rate (at least FROZEN_MIN_S),
                    or a good-count that kept reporting the same number for UNCHANGED_FACTOR x its rate while the
                    machine was running
  link_gap          a stretch the collector could not read after a dropped connection (brief 336)
  gap               two values further apart than the larger of GAP_MIN_S and GAP_FACTOR x the usual rate
  counter_reset     a counter went down to (nearly) zero: a PLC restart or a reset. Handled, never negative production
  counter_rollover  a counter wrapped past its maximum (16 or 32 bit, or a declared maximum). Handled
  counter_backwards a counter went down by a small amount: not a reset and not a rollover. A problem
  out_of_range      a value outside the machine's physical limits (or a negative count or speed)
  bad_quality       the source marked the reading Bad or Uncertain (the collector sends it as no value)
  future_timestamp  a value stamped more than CLOCK_LIMIT_S after it arrived
Per connection:
  clock_drift       the collector clock is more than CLOCK_LIMIT_S off ours
  source_clock      the source's own clock is wrong (``rules.source_clock``, brief 366); a note once corrected
Per list of stops:
  duplicate_stop    two stops of one machine that start within DUP_WINDOW_S, or one inside the other

A finding is a ``problem`` (the KPIs it feeds should say "check this") or a ``note`` (handled, shown for
transparency, KPIs stay trusted). KPIs computed across a gap show the gap and never fill it.

Read-only toward plant systems: this reads values already stored and decides nothing about parts.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Iterable, Literal, Mapping, Optional, Sequence

from . import source_clock
from .signals import DEFAULT_STATE_RULE, StateRule

FROZEN_FACTOR = 5
FROZEN_MIN_S = 60.0
UNCHANGED_FACTOR = 10
UNCHANGED_MIN_S = 120.0
GAP_MIN_S = 300.0
GAP_FACTOR = 1.5
CLOCK_LIMIT_S = 120.0
RESET_FRACTION = 0.1
ROLLOVER_MODULI = (65_535, 2**31 - 1, 2**32 - 1)
ROLLOVER_NEAR = 0.9
DEFAULT_PERIOD_S = 60.0
MIN_PERIOD_S = 1.0
MAX_PERIOD_S = 300.0
DUP_WINDOW_S = 2.0
PERIOD_SAMPLE = 200

PERIODIC_ROLES = ("good_count", "reject_count", "speed")
COUNTER_ROLES = ("good_count", "reject_count")
NON_NEGATIVE_ROLES = ("good_count", "reject_count", "speed")

CODES = ("frozen", "gap", "counter_reset", "counter_rollover", "counter_backwards", "out_of_range", "bad_quality",
         "future_timestamp", "clock_drift", "duplicate_stop", "link_gap",
         "source_clock")
TITLES = {
    "frozen": "Frozen", "gap": "Gap in the data", "counter_reset": "Counter reset", "counter_rollover": "Counter rollover",
    "counter_backwards": "Counter went backwards", "out_of_range": "Value outside physical limits",
    "bad_quality": "Bad or uncertain quality", "future_timestamp": "Timestamp from the future",
    "clock_drift": "Collector clock off", "duplicate_stop": "Duplicate stop", "link_gap": "Not read",
    "source_clock": "Source clock wrong",
}
ROLE_LABELS = {"run_state": "machine state", "good_count": "good count", "reject_count": "reject count",
               "fault_code": "stop reason", "speed": "speed"}
KPI_NEEDS: dict[str, tuple[str, ...]] = {
    "availability": ("run_state",),
    "performance": ("good_count",),
    "quality": ("good_count", "reject_count"),
    "oee": ("run_state", "good_count", "reject_count"),
}
KPIS = tuple(KPI_NEEDS)

Severity = Literal["problem", "note"]
Interval = tuple[datetime, datetime]


# ---- inputs -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Sample:
    ts: datetime
    value: Any                                   # a number, text, or None (the source said Bad / Uncertain)
    received_at: Optional[datetime] = None


@dataclass(frozen=True)
class Limits:
    """Physical limits for a signal, from the machine's record (rated speed, count range). Either end may be open."""
    min: Optional[float] = None
    max: Optional[float] = None
    counter_max: Optional[float] = None          # the value a counter wraps after (rollover), when it is known


@dataclass(frozen=True)
class SignalSpec:
    address: str
    machine_id: str
    role: str
    machine_name: Optional[str] = None
    limits: Limits = field(default_factory=Limits)


@dataclass(frozen=True)
class StopRef:
    machine_id: str
    start: datetime
    end: Optional[datetime] = None
    reason: Optional[str] = None
    ref: str = ""


# ---- outputs ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Finding:
    code: str
    severity: Severity
    address: str
    machine_id: str
    role: str
    start: datetime
    end: Optional[datetime]                      # None: still going on
    detail: str
    fix: Optional[Literal["connection", "mapping"]] = None
    producing: bool = False                      # the machine was running while it lasted
    count: int = 1

    @property
    def ongoing(self) -> bool:
        return self.end is None

    @property
    def title(self) -> str:
        return TITLES[self.code]

    def minutes(self, now: datetime) -> float:
        return round(max(0.0, ((self.end or now) - self.start).total_seconds()) / 60.0, 1)

    @property
    def key(self) -> str:
        return f"{self.code}:{self.address}:{self.start.strftime('%Y%m%dT%H%M%SZ')}"


@dataclass(frozen=True)
class Trust:
    status: Literal["trusted", "check", "not_enough_data"]
    reasons: tuple[str, ...] = ()
    gaps: tuple[Interval, ...] = ()
    minutes_affected: float = 0.0

    @property
    def label(self) -> str:
        return {"trusted": "Trusted", "check": "Check this", "not_enough_data": "Not enough data"}[self.status]


@dataclass(frozen=True)
class SignalQuality:
    spec: SignalSpec
    samples: int
    last_ts: Optional[datetime]
    last_value: Any
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class Assessment:
    start: datetime
    end: datetime
    signals: tuple[SignalQuality, ...]
    findings: tuple[Finding, ...]
    kpis: Mapping[str, Trust]
    machine_kpis: Mapping[str, Mapping[str, Trust]]


# ---- helpers ----------------------------------------------------------------------------------------

def _number(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    return None


def _clean(samples: Iterable[Sample]) -> list[Sample]:
    """Oldest first, one reading per time (the later one wins)."""
    by_ts: dict[datetime, Sample] = {}
    for s in samples:
        by_ts[s.ts] = s
    return [by_ts[t] for t in sorted(by_ts)]


def expected_period(samples: Sequence[Sample]) -> float:
    """The usual seconds between readings: the median of the recent spacings, kept between 1 s and 5 min. With too
    few readings to know, a minute."""
    ts = [s.ts for s in samples[-PERIOD_SAMPLE:]]
    gaps = [(b - a).total_seconds() for a, b in zip(ts, ts[1:]) if b > a]
    if len(gaps) < 2:
        return DEFAULT_PERIOD_S
    return min(MAX_PERIOD_S, max(MIN_PERIOD_S, statistics.median(gaps)))


def merge(intervals: Iterable[Interval]) -> list[Interval]:
    out: list[Interval] = []
    for a, b in sorted(i for i in intervals if i[1] > i[0]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def overlap_seconds(a: datetime, b: datetime, windows: Sequence[Interval]) -> float:
    return sum(max(0.0, (min(b, y) - max(a, x)).total_seconds()) for x, y in windows)


def running_windows(state_samples: Sequence[Sample], end: datetime, rule: StateRule = DEFAULT_STATE_RULE
                    ) -> list[Interval]:
    """When the machine was running, from its state readings (a reading holds until the next one)."""
    ss = [s for s in _clean(state_samples) if s.value is not None]
    out: list[Interval] = []
    for cur, nxt in zip(ss, ss[1:] + [None]):  # type: ignore[operator]
        if rule.classify(cur.value) == "running":
            out.append((cur.ts, nxt.ts if nxt is not None else end))
    return merge(out)


def _fmt(ts: datetime) -> str:
    return ts.strftime("%H:%M")


def _span(m: float) -> str:
    return f"{m:.0f} min" if m >= 1 else "under a minute"


# ---- counters ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class CounterEvent:
    kind: Literal["reset", "rollover", "backwards"]
    ts: datetime
    before: float
    after: float


def _modulus(prev: float, cur: float, declared: Optional[float]) -> Optional[float]:
    for m in ((declared,) if declared else ()) + ROLLOVER_MODULI:
        if m and prev >= ROLLOVER_NEAR * m and cur <= (1 - ROLLOVER_NEAR) * m:
            return m
    return None


def counter_deltas(samples: Sequence[Sample], *, counter_max: Optional[float] = None
                   ) -> tuple[list[tuple[datetime, float]], list[CounterEvent]]:
    """Production per reading, never negative. A reset counts what it shows after the reset; a rollover counts
    the wrap; a small step back counts nothing (and is reported)."""
    deltas: list[tuple[datetime, float]] = []
    events: list[CounterEvent] = []
    prev: Optional[float] = None
    for s in _clean(samples):
        cur = _number(s.value)
        if cur is None or not math.isfinite(cur):
            continue
        if prev is not None:
            if cur >= prev:
                deltas.append((s.ts, cur - prev))
            else:
                m = _modulus(prev, cur, counter_max)
                if m is not None:
                    events.append(CounterEvent("rollover", s.ts, prev, cur))
                    deltas.append((s.ts, (m + 1 - prev) + cur))
                elif cur <= RESET_FRACTION * prev:
                    events.append(CounterEvent("reset", s.ts, prev, cur))
                    deltas.append((s.ts, cur))
                else:
                    events.append(CounterEvent("backwards", s.ts, prev, cur))
                    deltas.append((s.ts, 0.0))
        prev = cur
    return deltas, events


# ---- per-signal checks ------------------------------------------------------------------------------

def _fix(code: str) -> Optional[str]:
    return {"frozen": "connection", "gap": "connection", "bad_quality": "connection", "future_timestamp": "connection",
            "link_gap": "connection",
            "clock_drift": "connection", "source_clock": "connection", "out_of_range": "mapping", "counter_backwards": "mapping"}.get(code)


def _mk(spec: SignalSpec, code: str, severity: Severity, start: datetime, end: Optional[datetime], detail: str, *,
        producing: bool = False, count: int = 1) -> Finding:
    return Finding(code=code, severity=severity, address=spec.address, machine_id=spec.machine_id, role=spec.role,
                   start=start, end=end, detail=detail, fix=_fix(code), producing=producing, count=count)  # type: ignore[arg-type]


def _frozen(spec: SignalSpec, ss: Sequence[Sample], now: datetime, period: float,
            producing: Optional[Sequence[Interval]]) -> list[Finding]:
    out: list[Finding] = []
    numeric = [s for s in ss if s.value is not None]
    if not numeric:
        return out
    last = numeric[-1]
    stale_after = max(FROZEN_FACTOR * period, FROZEN_MIN_S)
    silent = (now - last.ts).total_seconds()
    unchanged_ongoing = False
    if spec.role == "good_count" and producing:
        threshold = max(UNCHANGED_FACTOR * period, UNCHANGED_MIN_S)
        i = 0
        while i < len(numeric):
            j = i
            while j + 1 < len(numeric) and _number(numeric[j + 1].value) == _number(numeric[i].value) \
                    and _number(numeric[i].value) is not None:
                j += 1
            a, b = numeric[i].ts, numeric[j].ts
            if j > i and overlap_seconds(a, b, producing) >= threshold:
                is_last = j == len(numeric) - 1
                unchanged_ongoing = is_last
                mins = (b - a).total_seconds() / 60
                out.append(_mk(spec, "frozen", "problem", a, None if is_last else b,
                               f"reads {numeric[i].value:g} for {_span(mins)} while the machine was running"
                               if isinstance(numeric[i].value, (int, float)) else
                               f"unchanged for {_span(mins)} while the machine was running",
                               producing=True))
            i = j + 1
    if silent > stale_after and not unchanged_ongoing:
        run = overlap_seconds(last.ts, now, producing) if producing else 0.0
        out.append(_mk(spec, "frozen", "problem", last.ts, None,
                       f"no new value since {_fmt(last.ts)} ({_span(silent / 60)}; it usually reports about every "
                       f"{period:.0f} s)", producing=run >= FROZEN_MIN_S))
    return out


def _gaps(spec: SignalSpec, ss: Sequence[Sample], period: float,
          producing: Optional[Sequence[Interval]]) -> list[Finding]:
    out: list[Finding] = []
    limit = max(GAP_MIN_S, GAP_FACTOR * period)
    for a, b in zip(ss, ss[1:]):
        secs = (b.ts - a.ts).total_seconds()
        if secs > limit:
            out.append(_mk(spec, "gap", "problem", a.ts, b.ts,
                           f"no values from {_fmt(a.ts)} to {_fmt(b.ts)} ({_span(secs / 60)}); the KPIs across it "
                           "are shown with the gap, not filled in",
                           producing=bool(producing) and overlap_seconds(a.ts, b.ts, producing) > 0))
    return out


def _runs(ss: Sequence[Sample], bad) -> list[tuple[int, int]]:
    out, i = [], 0
    while i < len(ss):
        if bad(ss[i]):
            j = i
            while j + 1 < len(ss) and bad(ss[j + 1]):
                j += 1
            out.append((i, j))
            i = j + 1
        else:
            i += 1
    return out


def _limits_text(spec: SignalSpec) -> str:
    lo, hi = spec.limits.min, spec.limits.max
    if lo is None and spec.role in NON_NEGATIVE_ROLES:
        lo = 0.0
    if lo is not None and hi is not None:
        return f"{lo:g} to {hi:g}"
    return f"at least {lo:g}" if lo is not None else f"at most {hi:g}"


def _bounds(spec: SignalSpec) -> tuple[Optional[float], Optional[float]]:
    lo, hi = spec.limits.min, spec.limits.max
    if lo is None and spec.role in NON_NEGATIVE_ROLES:
        lo = 0.0
    return lo, hi


def _outside(spec: SignalSpec, value: Any) -> bool:
    v = _number(value)
    if v is None:
        return False
    lo, hi = _bounds(spec)
    return (not math.isfinite(v)) or (lo is not None and v < lo) or (hi is not None and v > hi)


def _out_of_range(spec: SignalSpec, ss: Sequence[Sample]) -> list[Finding]:
    out = []
    for i, j in _runs(ss, lambda s: _outside(spec, s.value)):
        nxt = ss[j + 1].ts if j + 1 < len(ss) else None
        worst = max((ss[k] for k in range(i, j + 1)), key=lambda s: abs(_number(s.value) or 0.0))
        out.append(_mk(spec, "out_of_range", "problem", ss[i].ts, nxt,
                       f"read {worst.value:g} ({j - i + 1} reading(s)); this machine's limits are {_limits_text(spec)}",
                       count=j - i + 1))
    return out


def _bad_quality(spec: SignalSpec, ss: Sequence[Sample]) -> list[Finding]:
    out = []
    for i, j in _runs(ss, lambda s: s.value is None):
        nxt = ss[j + 1].ts if j + 1 < len(ss) else None
        out.append(_mk(spec, "bad_quality", "problem", ss[i].ts, nxt,
                       f"the source marked {j - i + 1} reading(s) Bad or Uncertain from {_fmt(ss[i].ts)}; "
                       "they are not used", count=j - i + 1))
    return out


def _counters(spec: SignalSpec, ss: Sequence[Sample]) -> list[Finding]:
    _d, events = counter_deltas(ss, counter_max=spec.limits.counter_max)
    out = []
    for e in events:
        if e.kind == "reset":
            out.append(_mk(spec, "counter_reset", "note", e.ts, e.ts,
                           f"went from {e.before:g} to {e.after:g} at {_fmt(e.ts)}: a reset, not negative production"))
        elif e.kind == "rollover":
            out.append(_mk(spec, "counter_rollover", "note", e.ts, e.ts,
                           f"wrapped from {e.before:g} to {e.after:g} at {_fmt(e.ts)}: counted as production"))
        else:
            out.append(_mk(spec, "counter_backwards", "problem", e.ts, e.ts,
                           f"went back from {e.before:g} to {e.after:g} at {_fmt(e.ts)}; it is not a reset or a "
                           "rollover, so check the tag"))
    return out


def _future(spec: SignalSpec, ss: Sequence[Sample], now: datetime) -> list[Finding]:
    ahead = []
    for s in ss:
        arrived = s.received_at or now
        skew = (s.ts - arrived).total_seconds()
        if skew > CLOCK_LIMIT_S:
            ahead.append((s, skew))
    if not ahead:
        return []
    first, worst = ahead[0][0], max(sk for _s, sk in ahead)
    return [_mk(spec, "future_timestamp", "problem", first.ts, ahead[-1][0].ts,
                f"{len(ahead)} value(s) stamped up to {worst / 60:.0f} min ahead of when they arrived: the "
                "source clock is wrong", count=len(ahead))]


def check_signal(spec: SignalSpec, samples: Sequence[Sample], *, now: datetime,
                 producing: Optional[Sequence[Interval]] = None) -> list[Finding]:
    """Every per-signal rule for one mapped signal. ``producing``: when its machine was running (None: unknown,
    so nothing is called production-affecting)."""
    ss = _clean(samples)
    if not ss:
        return []
    out: list[Finding] = []
    # usable: a number inside the limits. A Bad reading or a wild one proves the source answered, so it breaks no
    # gap, but it is neither counted nor allowed to look like a counter reset.
    usable = [s for s in ss if s.value is not None and not _outside(spec, s.value)]
    period = expected_period(usable)
    out += _bad_quality(spec, ss)
    out += _out_of_range(spec, ss)
    out += _future(spec, ss, now)
    if spec.role in PERIODIC_ROLES:
        out += _gaps(spec, ss, period, producing)
        out += _frozen(spec, usable, now, period, producing)
    if spec.role in COUNTER_ROLES:
        out += _counters(spec, usable)
    return sorted(out, key=lambda f: (f.start, f.code))


def check_clock(drift_seconds: Optional[float], *, address: str = "", machine_id: str = "", now: datetime
                ) -> list[Finding]:
    """The collector clock against ours (seconds, ours minus theirs, as the health report carries it)."""
    if drift_seconds is None or abs(drift_seconds) <= CLOCK_LIMIT_S:
        return []
    side = "behind" if drift_seconds > 0 else "ahead of"
    return [Finding(code="clock_drift", severity="problem", address=address, machine_id=machine_id, role="",
                    start=now, end=None, fix="connection",
                    detail=f"the collector clock is {abs(drift_seconds) / 60:.0f} min {side} the server: check its "
                           "time sync (NTP)")]


def check_duplicate_stops(stops: Sequence[StopRef], *, now: datetime) -> list[Finding]:
    """Two stops of one machine starting within DUP_WINDOW_S of each other, or one lying inside another."""
    out: list[Finding] = []
    by_machine: dict[str, list[StopRef]] = {}
    for s in stops:
        by_machine.setdefault(s.machine_id, []).append(s)
    for mid, items in sorted(by_machine.items()):
        items.sort(key=lambda s: (s.start, s.end or now))
        for k, b in enumerate(items):
            for a in items[:k]:
                a_end, b_end = a.end or now, b.end or now
                same_start = abs((a.start - b.start).total_seconds()) <= DUP_WINDOW_S
                inside = a.start <= b.start and b_end <= a_end + timedelta(seconds=DUP_WINDOW_S)
                if same_start or inside:
                    out.append(Finding(
                        code="duplicate_stop", severity="problem", address=a.ref, machine_id=mid, role="run_state",
                        start=b.start, end=b.end, fix="mapping",
                        detail=f"two stops overlap from {_fmt(b.start)}: counted once, check that two sources are "
                               "not reporting the same stop"))
                    break
    return out


# ---- trust ------------------------------------------------------------------------------------------

def _clip(f: Finding, start: datetime, end: datetime) -> Optional[Interval]:
    a, b = max(f.start, start), min(f.end or end, end)
    return (a, b) if b > a else None


def trust_for(kpi: str, *, specs: Sequence[SignalSpec], quality: Mapping[str, SignalQuality],
              start: datetime, end: datetime) -> Trust:
    """trusted / check / not enough data for one KPI over [start, end), from the signals it is computed from."""
    needs = KPI_NEEDS[kpi]
    missing = [ROLE_LABELS[r] for r in needs if not any(s.role == r for s in specs)]
    if missing:
        return Trust("not_enough_data", (f"no {', '.join(missing)} signal is mapped",))
    empty = []
    for r in needs:
        mine = [quality[s.address] for s in specs if s.role == r and s.address in quality]
        if not any(q.samples for q in mine):
            empty.append(ROLE_LABELS[r])
    if empty:
        return Trust("not_enough_data", (f"no {', '.join(empty)} values in this period",))
    addrs = {s.address for s in specs if s.role in needs}
    problems = [f for q in quality.values() if q.spec.address in addrs for f in q.findings
                if f.severity == "problem"]
    clipped = [(f, c) for f in problems if (c := _clip(f, start, end)) is not None]
    if not clipped:
        return Trust("trusted")
    reasons: list[str] = []
    for f, _c in sorted(clipped, key=lambda x: x[1][0]):
        who = f"{ROLE_LABELS.get(f.role, 'data')}: " if f.role else ""
        text = f"{who}{f.title.lower()}, {f.detail}"
        if text not in reasons:
            reasons.append(text)
    gaps = tuple(merge(c for f, c in clipped if f.code in ("gap", "link_gap")))
    mins = round(sum((b - a).total_seconds() for a, b in merge(c for _f, c in clipped)) / 60.0, 1)
    return Trust("check", tuple(reasons[:5]), gaps, mins)


def assess(specs: Sequence[SignalSpec], samples: Mapping[str, Sequence[Sample]], *, start: datetime, end: datetime,
           now: datetime, clock_drift_seconds: Optional[float] = None, stops: Sequence[StopRef] = (),
           state_rule: StateRule = DEFAULT_STATE_RULE,
           link_gaps: Sequence[tuple[datetime, datetime, Sequence[str]]] = (),
           wrong_clocks: Sequence[tuple[Sequence[str], str, Severity]] = ()) -> Assessment:
    """All checks for a line's mapped signals, and a trust label for each KPI (line level and per machine)."""
    by_machine: dict[str, list[SignalSpec]] = {}
    for sp in specs:
        by_machine.setdefault(sp.machine_id, []).append(sp)
    windows: dict[str, list[Interval]] = {}
    for mid, sps in by_machine.items():
        st = [s for sp in sps if sp.role == "run_state" for s in samples.get(sp.address, ())]
        if st:
            windows[mid] = running_windows(st, now, state_rule)
    quality: dict[str, SignalQuality] = {}
    for sp in specs:
        ss = _clean(samples.get(sp.address, ()))
        fs = check_signal(sp, ss, now=now, producing=windows.get(sp.machine_id))
        fs += [_mk(sp, "link_gap", "problem", a, b,
                   f"the connection dropped and nothing could be read from {_fmt(a)} to {_fmt(b)} "
                   f"({_span((b - a).total_seconds() / 60)}); it is not counted as running or stopped")
               for a, b, addresses in link_gaps if not addresses or sp.address in addresses]
        if sp.role == "run_state":                                        # said once per machine, on its state
            fs += [_mk(sp, "source_clock", severity, start, None, detail)
                   for addresses, detail, severity in wrong_clocks if sp.address in addresses]
        last = next((s for s in reversed(ss) if s.value is not None), None)
        quality[sp.address] = SignalQuality(sp, len(ss), last.ts if last else None, last.value if last else None,
                                            tuple(fs))
    extra = check_clock(clock_drift_seconds, now=now) + check_duplicate_stops(stops, now=now)
    findings = sorted([f for q in quality.values() for f in q.findings] + extra, key=lambda f: (f.start, f.code))
    kpis = {k: trust_for(k, specs=specs, quality=quality, start=start, end=end) for k in KPIS}
    per_machine = {mid: {k: trust_for(k, specs=sps, quality=quality, start=start, end=end) for k in KPIS}
                   for mid, sps in by_machine.items()}
    extra += [f for q in quality.values() for f in q.findings
              if f.code == "source_clock" and f.severity == "problem"]
    if any(f.code in ("clock_drift", "duplicate_stop", "source_clock") for f in extra):
        for k, t in list(kpis.items()):
            if t.status == "trusted":
                kpis[k] = Trust("check", tuple(f.detail for f in extra[:3]))
    return Assessment(start=start, end=end, signals=tuple(quality.values()), findings=tuple(findings), kpis=kpis,
                      machine_kpis=per_machine)


def _limits(params: Mapping[str, Any]) -> Limits:
    def num(k: str) -> Optional[float]:
        v = params.get(k)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
    return Limits(min=num("min"), max=num("max"), counter_max=num("counter_max"))


def assess_inputs(inputs: Any, *, start: datetime, end: datetime, now: datetime) -> Assessment:
    """``assess`` over what ``store.data_quality.line_inputs`` returns (read by attribute, so the store and the
    rules stay apart): mapped signals with their limits (``min`` / ``max`` / ``counter_max`` in the map's params,
    from the machine's record), raw samples, the collector clock and the derived stops."""
    kept = getattr(inputs, "kept_from", None)      # nothing before this is held: that is not a gap (brief 376)
    if kept is not None and start < kept:
        start = min(kept, end)
    specs, seen = [], set()
    for m in inputs.signals:
        if m.address in seen:                      # one address, one signal: the same tag on two connections is one
            continue
        seen.add(m.address)
        specs.append(SignalSpec(m.address, str(m.machine_id), m.role, m.machine_name, _limits(m.params or {})))
    data: dict[str, list[Sample]] = {}
    for r in inputs.samples:
        data.setdefault(r.address, []).append(Sample(r.ts, r.value if not isinstance(r.value, str) else _text(r.value),
                                                     r.received_at))
    stops = [StopRef(str(x.machine_id), x.started_at, x.ended_at, x.reason_code, str(x.id)) for x in inputs.stops]
    return assess(specs, data, start=start, end=end, now=now, clock_drift_seconds=inputs.drift_seconds, stops=stops,
                  link_gaps=[(g.start, g.end, ()) for g in getattr(inputs, "link_gaps", ())],
                  wrong_clocks=_wrong_clocks(getattr(inputs, "clocks", ())))


def _wrong_clocks(clocks: Sequence[Any]) -> list[tuple[Sequence[str], str, Severity]]:
    """From the store's clock facts: a wrong clock is a problem, or a note when the accepted correction covers it."""
    out: list[tuple[Sequence[str], str, Severity]] = []
    for c in clocks:
        if not source_clock.wrong(c.verdict) or c.offset_s is None:
            continue
        if c.verdict != "jumping" and c.corrected_s is not None \
                and abs(c.offset_s - c.corrected_s) < source_clock.LIMIT_S:
            out.append((c.addresses, f"{c.label}: its clock is still wrong and the numbers are corrected by the "
                                     f"{source_clock.about(c.corrected_s)} a person accepted. "
                                     f"{source_clock.FIX_AT_PLANT}", "note"))
        else:
            out.append((c.addresses, source_clock.describe(c.label, c.verdict, c.offset_s, c.hint), "problem"))
    return out


def _text(v: str) -> Any:
    """A text reading is kept as text (a state name); a numeric string is a number."""
    try:
        return float(v)
    except ValueError:
        return v


def frozen_alerts(findings: Iterable[Finding]) -> list[Finding]:
    """Frozen signals that are frozen right now, while their machine was running: the ones that warrant an alert.
    The finding's key carries when it started, so one episode alerts once however often this is evaluated."""
    return [f for f in findings if f.code == "frozen" and f.ongoing and f.producing]


__all__ = [
    "Assessment", "CODES", "COUNTER_ROLES", "CLOCK_LIMIT_S", "CounterEvent", "Finding", "KPIS", "KPI_NEEDS", "Limits",
    "PERIODIC_ROLES", "ROLE_LABELS", "Sample", "SignalQuality", "SignalSpec", "StopRef", "TITLES", "Trust", "assess",
    "assess_inputs", "check_clock", "check_duplicate_stops", "check_signal", "counter_deltas", "expected_period", "frozen_alerts",
    "merge", "running_windows", "trust_for",
]
