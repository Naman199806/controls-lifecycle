"""Deterministic, seeded simulation of one production line (brief 102): what a change does to OEE before
anyone buys anything.

The model is a serial line: stations in machine order, a finite buffer between each pair, and per station a
running cycle time, a number of identical machines (a "second machine" is parallel = 2), a scrap rate and the
ways it stops (reason, stops per operating hour, mean duration and its coefficient of variation). Stops of the
whole line (no machine) are time-based. The engine is a fluid-flow discrete-event simulation (Gershwin,
Manufacturing Systems Engineering, 1994, ch. 3-4; continuous-material two-machine-line models):

    station rate          = machines up x 60 / cycle seconds         parts per minute, 0 while down
    starved               = upstream buffer empty: rate <= what flows in
    blocked               = downstream buffer full: rate x (1 - scrap) <= what the next station takes
    buffer level          changes at (rate in x (1 - scrap)) - (rate out), between events
    stop                  = operation-dependent: a station's stop clocks run only while it works, so a
                            starved or blocked station wears its clocks more slowly. Time between stops is
                            exponential with the given rate; durations are lognormal with the given mean and CV
                            (CV 0 = always the mean)
    events                = a stop, a repair, a buffer running empty or full, the end of the run. Between
                            events every rate is constant, so the run is exact for the model (no time step)

Outputs per replication: good units off the last station, OEE = good x line ideal cycle / planned production
time (ISO 22400; planned downtime is outside the run, as in rules.kpi), throughput per hour, and per station the
share of time down, starved and blocked. The bottleneck is the station that is least often starved or blocked
(the active-period idea of Roser, Nakano & Tanaka, 2001): the one with the largest active share.

Replications use seeds derived from one seed, so the same model, seed and settings give the same numbers; a
what-if runs the baseline and the changed model on the same seeds (common random numbers), and its ranges are
P10-P90 of the paired differences. Each result carries the engine version and the model version (a hash of the
model). No LLM, no I/O. These are planning estimates; nothing here says a part is compatible or safe to install.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from collections.abc import Sequence
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .kpi import Period, Stop, oee
from .payback import PaybackInputs, Range

ENGINE_VERSION = "line-sim-1.0"
LINE_SIM_SOURCE = (
    "Fluid-flow discrete-event model of a serial line with finite buffers and operation-dependent stops "
    "(Gershwin, Manufacturing Systems Engineering, 1994); OEE as in ISO 22400-2:2014 (planned downtime excluded); "
    "bottleneck by the active-period method (Roser, Nakano & Tanaka, 2001). Seeded Monte Carlo, P10-P90 ranges. "
    "Planning estimates, not guarantees.")
DEFAULT_TOLERANCE_POINTS = 5.0
DEFAULT_CYCLE_SECONDS = 60.0         # placeholder when no production data gives one (flagged as missing)
MAX_STATIONS = 30
MAX_MODES = 30
MAX_REPLICATIONS = 200
MAX_HORIZON_MINUTES = 31 * 24 * 60
MAX_BUFFER = 1_000_000
MAX_PARALLEL = 20
MAX_EVENTS_PER_RUN = 400_000
MAX_WORK = 1_000_000                 # replications x estimated events: past this the request is too big
_EPS = 1e-9
CLEAR_BOTTLENECK = 0.6           # share of runs a station must limit to be called the bottleneck after a change


class LineSimInputError(ValueError):
    """A model or setting the engine cannot use. A plain ValueError like rules.payback's; the API answers 422."""

    def __init__(self, message: str, *, details: Optional[dict] = None):
        super().__init__(message)
        self.message = message
        self.field = (details or {}).get("field")


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---- model ---------------------------------------------------------------------------------

class StopMode(_Frozen):
    """One way a station (or the whole line) stops."""
    reason_code: Optional[str] = None
    label: str
    events_per_hour: float = Field(ge=0, description="Stops per operating hour (per planned hour for line stops)")
    mean_minutes: float = Field(ge=0)
    cv: float = Field(default=1.0, ge=0, le=10, description="Duration std / mean; 1 is exponential-like, 0 fixed")
    observed_events: int = 0
    observed_minutes: float = 0


class Station(_Frozen):
    key: str = Field(min_length=1, max_length=100, description="Machine id (or any unique key)")
    name: str = Field(min_length=1, max_length=200)
    cycle_seconds: float = Field(description="Running cycle time of one machine, seconds per part")
    parallel: int = Field(default=1, description="Identical machines working side by side")
    scrap_rate: float = Field(default=0.0, description="Share of this station's output that is scrap")
    stops: list[StopMode] = Field(default_factory=list)
    sources: dict[str, str] = Field(default_factory=dict, description="Where each number came from")


class ActualKpis(_Frozen):
    """What the line actually did in the window the model was built from (rules.kpi)."""
    oee: Optional[float]
    availability: Optional[float]
    performance: Optional[float]
    quality: Optional[float]
    planned_production_minutes: float
    good_count: int
    total_count: int


class ModelWindow(_Frozen):
    start: datetime
    end: datetime
    days: float


class LineModel(_Frozen):
    line_id: Optional[str] = None
    name: str = "Line"
    stations: list[Station]
    buffers: list[int] = Field(description="Capacity in parts between station i and i+1 (one fewer than stations)")
    line_stops: list[StopMode] = Field(default_factory=list, description="Stops of the whole line (no machine)")
    ideal_cycle_seconds: float = Field(description="Line ideal cycle time used for OEE (rules.kpi)")
    planned_minutes_per_week: float = Field(default=2400, description="Planned production minutes in a week")
    window: Optional[ModelWindow] = None
    actual: Optional[ActualKpis] = None
    missing: list[str] = Field(default_factory=list, description="What the data did not give; edit these")


def model_version(m: LineModel) -> str:
    """A short hash of the model: two runs with the same version simulated the same line."""
    raw = json.dumps(m.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return "m-" + hashlib.sha256(raw.encode()).hexdigest()[:12]


def _finite(v: float) -> bool:
    return isinstance(v, (int, float)) and not math.isnan(v) and not math.isinf(v)


def _bad(field: str, message: str) -> LineSimInputError:
    return LineSimInputError(message, details={"field": field})


def _check_mode(md: StopMode, where: str) -> None:
    for name, v in (("events per hour", md.events_per_hour), ("mean minutes", md.mean_minutes), ("cv", md.cv)):
        if not _finite(v) or v < 0:
            raise _bad("stops", f"{where}: {name} must be a number of 0 or more")
    if md.events_per_hour > 60:
        raise _bad("stops", f"{where}: more than 60 stops an hour is not a stop pattern; check the data")


def validate_model(m: LineModel) -> None:
    n = len(m.stations)
    if n == 0:
        raise _bad("stations", "the line needs at least one station")
    if n > MAX_STATIONS:
        raise _bad("stations", f"at most {MAX_STATIONS} stations")
    if len(m.buffers) != n - 1:
        raise _bad("buffers", f"{n} stations need {n - 1} buffer sizes (one between each pair)")
    keys = [s.key for s in m.stations]
    if len(set(keys)) != n:
        raise _bad("stations", "each station needs its own key (a machine appears once in the order)")
    for s in m.stations:
        if not _finite(s.cycle_seconds) or s.cycle_seconds <= 0 or s.cycle_seconds > 86400:
            raise _bad("cycle_seconds", f"{s.name}: cycle time must be above 0 and at most a day")
        if not 1 <= s.parallel <= MAX_PARALLEL:
            raise _bad("parallel", f"{s.name}: 1 to {MAX_PARALLEL} machines")
        if not _finite(s.scrap_rate) or not 0 <= s.scrap_rate < 1:
            raise _bad("scrap_rate", f"{s.name}: scrap rate must be from 0 up to (not including) 100%")
        if len(s.stops) > MAX_MODES:
            raise _bad("stops", f"{s.name}: at most {MAX_MODES} stop reasons")
        for md in s.stops:
            _check_mode(md, s.name)
    if len(m.line_stops) > MAX_MODES:
        raise _bad("line_stops", f"at most {MAX_MODES} line stop reasons")
    for md in m.line_stops:
        _check_mode(md, "line stops")
    for b in m.buffers:
        if not isinstance(b, int) or not 0 <= b <= MAX_BUFFER:
            raise _bad("buffers", f"buffer sizes must be whole numbers from 0 to {MAX_BUFFER}")
    if not _finite(m.ideal_cycle_seconds) or m.ideal_cycle_seconds <= 0:
        raise _bad("ideal_cycle_seconds", "the line ideal cycle time must be above 0")
    if not _finite(m.planned_minutes_per_week) or not 0 < m.planned_minutes_per_week <= 10080:
        raise _bad("planned_minutes_per_week", "planned minutes per week must be above 0 and at most 10080")


# ---- results -------------------------------------------------------------------------------

class Stat(_Frozen):
    p10: float
    p50: float
    p90: float
    mean: float


class StationStats(_Frozen):
    key: str
    name: str
    down: float
    starved: float
    blocked: float
    active: float
    bottleneck_share: float = Field(description="Share of replications in which this station was the bottleneck")


class Bottleneck(_Frozen):
    key: str
    name: str
    share: float


class SimResult(_Frozen):
    oee: Stat
    throughput_per_hour: Stat
    good_units: Stat
    stations: list[StationStats]
    bottleneck: Bottleneck
    replicate_oee: list[float]
    replicate_good: list[float]
    horizon_minutes: float
    replications: int
    seed: int
    model_version: str
    engine_version: str = ENGINE_VERSION
    source: str = LINE_SIM_SOURCE


def percentile(values: Sequence[float], q: float) -> float:
    """Linear interpolation between closest ranks (the usual 'type 7' definition)."""
    xs = sorted(values)
    if not xs:
        raise ValueError("no values")
    pos = (len(xs) - 1) * q
    lo = math.floor(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def _r(v: float, nd: int = 6) -> float:
    out = round(v, nd)
    return 0.0 if out == 0 else out


def _stat(values: Sequence[float], nd: int = 6) -> Stat:
    return Stat(p10=_r(percentile(values, 0.1), nd), p50=_r(percentile(values, 0.5), nd),
                p90=_r(percentile(values, 0.9), nd), mean=_r(sum(values) / len(values), nd))


# ---- engine --------------------------------------------------------------------------------

def _duration(rng: random.Random, md: StopMode) -> float:
    if md.mean_minutes <= 0:
        return 0.0
    if md.cv <= 0:
        return md.mean_minutes
    s2 = math.log(1 + md.cv * md.cv)
    return rng.lognormvariate(math.log(md.mean_minutes) - s2 / 2, math.sqrt(s2))


class _Modes:
    """The stop modes of one station (or the line) as one clock: with exponential times between stops, the
    first of several independent stops comes after Exp(total rate) and is mode k with probability rate_k /
    total (exactly the same process as one clock per mode, with less work)."""
    __slots__ = ("modes", "rate", "cum")

    def __init__(self, modes: Sequence[StopMode]):
        self.modes = [md for md in modes if md.events_per_hour > 0]
        self.rate = sum(md.events_per_hour for md in self.modes) / 60          # per operating minute
        acc, self.cum = 0.0, []
        for md in self.modes:
            acc += md.events_per_hour / 60
            self.cum.append(acc)

    def next_in(self, rng: random.Random) -> float:
        return rng.expovariate(self.rate) if self.rate > 0 else math.inf

    def pick(self, rng: random.Random) -> StopMode:
        u = rng.random() * self.rate
        for md, c in zip(self.modes, self.cum):
            if u < c:
                return md
        return self.modes[-1]


def _solve(mu: list[float], x: list[float], cap: list[int], keep: list[float]) -> list[float]:
    """Rates after starving (empty buffer upstream) and blocking (full buffer downstream), to a fixed point."""
    n = len(mu)
    r = list(mu)
    for _ in range(4 * n + 4):
        changed = False
        for i in range(1, n):
            if x[i - 1] <= _EPS:
                lim = r[i - 1] * keep[i - 1]
                if r[i] > lim:
                    r[i], changed = lim, True
        for i in range(n - 2, -1, -1):
            if x[i] >= cap[i] - _EPS:
                lim = r[i + 1] / keep[i]
                if r[i] > lim:
                    r[i], changed = lim, True
        if not changed:
            break
    return r


def _streams(seed: int, rep: int, key: str) -> tuple[random.Random, random.Random]:
    """Two random streams per station (times between stops; which stop and how long) keyed by the station, so a
    change to one station leaves every other station's draws as they were (common random numbers)."""
    return random.Random(f"{seed}:{rep}:{key}:t"), random.Random(f"{seed}:{rep}:{key}:d")


def _run_once(m: LineModel, horizon: float, seed: int, rep: int) -> tuple[float, list[tuple[float, float, float]]]:
    """One replication: good units and per station (down, starved, blocked) minutes."""
    st = m.stations
    n = len(st)
    cap = list(m.buffers)
    keep = [1 - s.scrap_rate for s in st]
    per = [60 / s.cycle_seconds for s in st]
    size = [s.parallel for s in st]
    modes = [_Modes(s.stops) for s in st]
    x = [c / 2 for c in cap]                                         # buffers start half full
    rt, rd = zip(*(_streams(seed, rep, s.key) for s in st))
    lt, ld = _streams(seed, rep, "(line)")
    clock = [[modes[i].next_in(rt[i]) for _ in range(size[i])] for i in range(n)]   # operating min to next stop
    until: list[list[Optional[float]]] = [[None] * size[i] for i in range(n)]    # repair end while down
    ups = list(size)
    line_modes = _Modes(m.line_stops)
    line_clock = line_modes.next_in(lt)                             # planned minutes to the next line stop
    line_until: Optional[float] = None
    down = [0.0] * n
    starved = [0.0] * n
    blocked = [0.0] * n
    good = 0.0
    t = 0.0
    events = 0
    while t < horizon - _EPS:
        events += 1
        if events > MAX_EVENTS_PER_RUN:
            raise _bad("horizon_minutes", "the run needs too many events; shorten the horizon or check stop rates")
        line_up = line_until is None
        mu = [ups[i] * per[i] for i in range(n)] if line_up else [0.0] * n
        r = _solve(mu, x, cap, keep)
        util = [(r[i] / mu[i]) if mu[i] > 0 else 0.0 for i in range(n)]
        # next event
        dt = horizon - t
        for i in range(n):
            ui = util[i]
            ci, wi = clock[i], until[i]
            for j in range(size[i]):
                w = wi[j]
                if w is not None:
                    if w - t < dt:
                        dt = w - t
                elif ui > 0 and ci[j] / ui < dt:
                    dt = ci[j] / ui
        if line_until is not None:
            dt = min(dt, line_until - t)
        elif line_clock < dt:
            dt = line_clock
        d = [0.0] * (n - 1)
        for i in range(n - 1):
            d[i] = r[i] * keep[i] - r[i + 1]
            if d[i] < -_EPS and x[i] > _EPS:
                dt = min(dt, x[i] / -d[i])
            elif d[i] > _EPS and x[i] < cap[i] - _EPS:
                dt = min(dt, (cap[i] - x[i]) / d[i])
        dt = max(dt, 0.0)
        # advance
        for i in range(n):
            down[i] += ((size[i] - ups[i]) / size[i] if line_up else 1.0) * dt
            if line_up and mu[i] > 0 and r[i] < mu[i] - _EPS:
                idle = (1 - r[i] / mu[i]) * (ups[i] / size[i]) * dt
                if i > 0 and x[i - 1] <= _EPS and r[i] <= r[i - 1] * keep[i - 1] + _EPS:
                    starved[i] += idle
                else:
                    blocked[i] += idle
            if util[i] > 0:
                used = util[i] * dt
                ci, wi = clock[i], until[i]
                for j in range(size[i]):
                    if wi[j] is None:
                        ci[j] -= used
        for i in range(n - 1):
            v = x[i] + d[i] * dt
            x[i] = 0.0 if v < _EPS else float(cap[i]) if v > cap[i] - _EPS else v
        good += r[-1] * keep[-1] * dt
        if line_up:
            line_clock -= dt
        t += dt
        # fire what is due at t (in a fixed order: stations, then the line)
        for i in range(n):
            ci, wi = clock[i], until[i]
            for j in range(size[i]):
                w = wi[j]
                if w is not None:
                    if w <= t + _EPS:
                        wi[j] = None
                        ups[i] += 1
                elif ci[j] <= _EPS:
                    end = t + _duration(rd[i], modes[i].pick(rd[i]))
                    ci[j] = modes[i].next_in(rt[i])
                    if end > t + _EPS:
                        wi[j] = end
                        ups[i] -= 1
        if line_until is not None:
            if line_until <= t + _EPS:
                line_until = None
        elif line_clock <= _EPS:
            end = t + _duration(ld, line_modes.pick(ld))
            line_clock = line_modes.next_in(lt)
            if end > t + _EPS:
                line_until = end
    return good, list(zip(down, starved, blocked))


def _check_run(horizon_minutes: float, replications: int, seed: int) -> None:
    if not _finite(horizon_minutes) or not 0 < horizon_minutes <= MAX_HORIZON_MINUTES:
        raise _bad("horizon_minutes", f"the horizon must be above 0 and at most {MAX_HORIZON_MINUTES} minutes")
    if not isinstance(replications, int) or not 1 <= replications <= MAX_REPLICATIONS:
        raise _bad("replications", f"replications must be 1 to {MAX_REPLICATIONS}")
    if not isinstance(seed, int) or not 0 <= seed < 2 ** 53:
        raise _bad("seed", "the seed must be a whole number of 0 or more")


def _work(m: LineModel, horizon: float) -> float:
    rate = sum(md.events_per_hour * s.parallel for s in m.stations for md in s.stops)
    rate += sum(md.events_per_hour for md in m.line_stops)
    return horizon / 60 * rate * 3 + 10


def simulate(m: LineModel, *, horizon_minutes: float, replications: int, seed: int) -> SimResult:
    """Run the model `replications` times for `horizon_minutes` of planned production time."""
    validate_model(m)
    _check_run(horizon_minutes, replications, seed)
    if _work(m, horizon_minutes) * replications > MAX_WORK:
        raise _bad("replications", "this run is too big for one request; use fewer replications or a shorter horizon")
    n = len(m.stations)
    goods: list[float] = []
    oees: list[float] = []
    per: list[list[tuple[float, float, float]]] = []
    for rep in range(replications):
        g, s = _run_once(m, horizon_minutes, seed, rep)
        goods.append(g)
        oees.append(g * m.ideal_cycle_seconds / 60 / horizon_minutes)
        per.append(s)
    bn_count = [0] * n
    for s in per:
        active = [1 - (st + bl) / horizon_minutes for (_, st, bl) in s]
        best = max(range(n), key=lambda i: (round(active[i], 9), -i))
        bn_count[best] += 1
    stations = []
    for i, s in enumerate(m.stations):
        dn = sum(p[i][0] for p in per) / replications / horizon_minutes
        sv = sum(p[i][1] for p in per) / replications / horizon_minutes
        bl = sum(p[i][2] for p in per) / replications / horizon_minutes
        stations.append(StationStats(key=s.key, name=s.name, down=_r(dn), starved=_r(sv), blocked=_r(bl),
                                     active=_r(1 - sv - bl), bottleneck_share=_r(bn_count[i] / replications)))
    top = max(range(n), key=lambda i: (bn_count[i], stations[i].active, -i))
    return SimResult(
        oee=_stat(oees), throughput_per_hour=_stat([g / horizon_minutes * 60 for g in goods], 3),
        good_units=_stat(goods, 3), stations=stations,
        bottleneck=Bottleneck(key=m.stations[top].key, name=m.stations[top].name,
                              share=_r(bn_count[top] / replications)),
        replicate_oee=[_r(v) for v in oees], replicate_good=[_r(v, 3) for v in goods],
        horizon_minutes=horizon_minutes, replications=replications, seed=seed, model_version=model_version(m))


# ---- what-if -------------------------------------------------------------------------------

class Change(_Frozen):
    """One change to the model, the way a proposal would change the line."""
    kind: Literal["reduce_stop", "cycle", "buffer", "add_machine", "scrap"]
    station: Optional[str] = Field(default=None, description="Station key (machine id)")
    reason_code: Optional[str] = Field(default=None, description="reduce_stop: one reason; empty = every reason")
    reduction: Optional[float] = Field(default=None, description="reduce_stop: share removed, 0 to 1")
    target: Literal["frequency", "duration"] = "frequency"
    cycle_seconds: Optional[float] = None
    buffer_index: Optional[int] = Field(default=None, description="buffer: 0 = between stations 1 and 2")
    capacity: Optional[int] = None
    count: int = Field(default=1, description="add_machine: machines added")
    scrap_rate: Optional[float] = None
    label: Optional[str] = Field(default=None, max_length=200)


def _station_index(m: LineModel, key: Optional[str]) -> int:
    for i, s in enumerate(m.stations):
        if s.key == key:
            return i
    raise _bad("station", f"no station {key!r} on this line model")


def _mode_matches(md: StopMode, code: Optional[str]) -> bool:
    k = (code or "").strip().casefold()
    return (md.reason_code or "").strip().casefold() == k or md.label.strip().casefold() == k


def apply_changes(m: LineModel, changes: Sequence[Change]) -> LineModel:
    """A new model with the changes applied in order; the given model is not modified."""
    stations = list(m.stations)
    buffers = list(m.buffers)
    for c in changes:
        if c.kind == "buffer":
            if c.buffer_index is None or not 0 <= c.buffer_index < len(buffers):
                raise _bad("buffer_index", f"buffer index must be 0 to {len(buffers) - 1}")
            if c.capacity is None or not 0 <= c.capacity <= MAX_BUFFER:
                raise _bad("capacity", f"buffer capacity must be 0 to {MAX_BUFFER}")
            buffers[c.buffer_index] = c.capacity
            continue
        i = _station_index(m, c.station)
        s = stations[i]
        if c.kind == "reduce_stop":
            if c.reduction is None or not _finite(c.reduction) or not 0 <= c.reduction <= 1:
                raise _bad("reduction", "reduction must be from 0 to 1")
            hit = [md for md in s.stops if c.reason_code is None or _mode_matches(md, c.reason_code)]
            if not hit:
                raise _bad("reason_code", f"{s.name} has no stop reason {c.reason_code!r} in the model")
            f = 1 - c.reduction
            new = []
            for md in s.stops:
                if md in hit:
                    md = md.model_copy(update={"events_per_hour": md.events_per_hour * f} if c.target == "frequency"
                                       else {"mean_minutes": md.mean_minutes * f})
                new.append(md)
            s = s.model_copy(update={"stops": new})
        elif c.kind == "cycle":
            if c.cycle_seconds is None or not _finite(c.cycle_seconds) or not 0 < c.cycle_seconds <= 86400:
                raise _bad("cycle_seconds", "cycle time must be above 0")
            s = s.model_copy(update={"cycle_seconds": c.cycle_seconds})
        elif c.kind == "add_machine":
            if not 1 <= c.count <= MAX_PARALLEL or s.parallel + c.count > MAX_PARALLEL:
                raise _bad("count", f"at most {MAX_PARALLEL} machines in one station")
            s = s.model_copy(update={"parallel": s.parallel + c.count})
        elif c.kind == "scrap":
            if c.scrap_rate is None or not _finite(c.scrap_rate) or not 0 <= c.scrap_rate < 1:
                raise _bad("scrap_rate", "scrap rate must be from 0 up to (not including) 1")
            s = s.model_copy(update={"scrap_rate": c.scrap_rate})
        stations[i] = s
    out = m.model_copy(update={"stations": stations, "buffers": buffers})
    validate_model(out)
    return out


class CompareResult(_Frozen):
    baseline: SimResult
    scenario: SimResult
    changes: list[Change]
    delta_oee_points: Stat = Field(description="Scenario minus baseline OEE, in points, paired by seed")
    delta_throughput_per_hour: Stat
    recovered_minutes_per_week: Stat = Field(
        description="Extra good units x line ideal cycle, scaled to the model's planned minutes per week")
    bottleneck_shifted: bool = Field(description="A different station limits the line in a clear majority of runs")
    summary: str
    engine_version: str = ENGINE_VERSION
    source: str = LINE_SIM_SOURCE


def _pct(v: float) -> str:
    return f"{v * 100:.1f}%"


def compare(m: LineModel, changes: Sequence[Change], *, horizon_minutes: float, replications: int,
            seed: int) -> CompareResult:
    """Baseline and changed line on the same seeds; the gain with P10-P90 ranges and the bottleneck shift."""
    changed = apply_changes(m, changes)
    base = simulate(m, horizon_minutes=horizon_minutes, replications=replications, seed=seed)
    scen = simulate(changed, horizon_minutes=horizon_minutes, replications=replications, seed=seed)
    d_oee = [(b - a) * 100 for a, b in zip(base.replicate_oee, scen.replicate_oee)]
    d_good = [b - a for a, b in zip(base.replicate_good, scen.replicate_good)]
    d_tp = [g / horizon_minutes * 60 for g in d_good]
    week = m.planned_minutes_per_week / horizon_minutes
    rec = [g * m.ideal_cycle_seconds / 60 * week for g in d_good]
    shifted = base.bottleneck.key != scen.bottleneck.key and scen.bottleneck.share >= CLEAR_BOTTLENECK
    do = _stat(d_oee, 3)
    summary = (f"Line OEE {_pct(base.oee.p50)} -> {_pct(scen.oee.p50)} (median of {replications} runs); "
               f"change {do.p10:+.1f} to {do.p90:+.1f} points (P10-P90). ")
    if shifted:
        summary += f"Bottleneck shifts from {base.bottleneck.name} to {scen.bottleneck.name}."
    elif base.bottleneck.key != scen.bottleneck.key:
        summary += (f"No clear bottleneck after the change: {scen.bottleneck.name} limits the line in "
                    f"{scen.bottleneck.share * 100:.0f}% of runs, {base.bottleneck.name} in most others.")
    else:
        summary += f"Bottleneck stays {base.bottleneck.name}."
    return CompareResult(baseline=base, scenario=scen, changes=list(changes), delta_oee_points=do,
                         delta_throughput_per_hour=_stat(d_tp, 3), recovered_minutes_per_week=_stat(rec, 2),
                         bottleneck_shifted=shifted, summary=summary)


def payback_inputs_from_sim(inputs: PaybackInputs, recovered: Range) -> PaybackInputs:
    """Payback inputs whose recovered minutes per week are the simulated range (P10, P90) instead of the
    loss x guessed reduction: loss = the high end, reduction = low / high to 1. A negative end counts as 0."""
    lo = max(0.0, recovered.low or 0.0)
    hi = max(0.0, recovered.high or 0.0)
    lo = min(lo, hi)
    hi = min(hi, 10080.0)
    if hi <= 0:
        return inputs.model_copy(update={"loss_minutes_per_week": 0, "expected_reduction": Range(low=0, high=0)})
    low_share = round(lo / hi, 6)
    return inputs.model_copy(update={
        "loss_minutes_per_week": int(hi) if float(hi).is_integer() else round(hi, 3),
        "expected_reduction": Range(low=int(low_share) if float(low_share).is_integer() else low_share, high=1)})


# ---- build from data -----------------------------------------------------------------------

def _sec(dt: datetime) -> float:
    return dt.timestamp()


def _clip_min(s: Stop, lo: float, hi: float) -> float:
    return max(0.0, min(_sec(s.end), hi) - max(_sec(s.start), lo)) / 60


def _union_min(stops: Sequence[Stop], lo: float, hi: float) -> float:
    iv = sorted((max(_sec(s.start), lo), min(_sec(s.end), hi)) for s in stops)
    total, cur = 0.0, None
    for a, b in iv:
        if b <= a:
            continue
        if cur and a <= cur[1]:
            cur = (cur[0], max(cur[1], b))
        else:
            if cur:
                total += cur[1] - cur[0]
            cur = (a, b)
    if cur:
        total += cur[1] - cur[0]
    return total / 60


def _modes(stops: Sequence[Stop], lo: float, hi: float, hours: float) -> list[StopMode]:
    groups: dict[str, list[tuple[Stop, float]]] = {}
    for s in stops:
        mins = _clip_min(s, lo, hi)
        if mins <= 0:
            continue
        groups.setdefault((s.reason_code or s.reason_text or "").strip(), []).append((s, mins))
    out = []
    for key, items in sorted(groups.items(), key=lambda kv: (-sum(x[1] for x in kv[1]), kv[0])):
        durs = [x[1] for x in items]
        mean = sum(durs) / len(durs)
        cv = 1.0
        if len(durs) >= 2 and mean > 0:
            var = sum((d - mean) ** 2 for d in durs) / len(durs)
            cv = round(math.sqrt(var) / mean, 4)
        first = items[0][0]
        label = (f"{first.reason_code} · {first.reason_text}" if first.reason_code and first.reason_text
                 and first.reason_code != first.reason_text else first.reason_code or first.reason_text
                 or "No reason given")
        out.append(StopMode(reason_code=first.reason_code or (first.reason_text or None), label=label[:200],
                            events_per_hour=round(len(durs) / hours, 6) if hours > 0 else 0.0,
                            mean_minutes=round(mean, 4), cv=cv, observed_events=len(durs),
                            observed_minutes=round(sum(durs), 3)))
    return out


def build_model(machines: Sequence[tuple[str, str]], periods: Sequence[Period], stops: Sequence[Stop], *,
                start: datetime, end: datetime, line_id: Optional[str] = None, name: str = "Line") -> LineModel:
    """A first line model from what the plant already has: machine order (as given), ideal cycle times and
    counts from production rows, stop frequency and duration per machine and reason from unplanned stops,
    scrap rates. Buffers and anything the data does not give are flagged in `missing` for the engineer."""
    if not machines:
        raise _bad("stations", "the line has no machines to simulate; add machines first")
    if len(machines) > MAX_STATIONS:
        raise _bad("stations", f"at most {MAX_STATIONS} stations")
    lo, hi = _sec(start), _sec(end)
    days = (hi - lo) / 86400
    missing: list[str] = []
    in_win = [p for p in periods if lo <= _sec(p.start) < hi]
    line_ps = [p for p in in_win if p.machine_id is None] or in_win
    unplanned = [s for s in stops if not s.planned and _sec(s.end) > lo and _sec(s.start) < hi]
    actual: Optional[ActualKpis] = None
    ppt = 0.0
    line_ideal: Optional[float] = None
    perf: Optional[float] = None
    if line_ps:
        k = oee(line_ps, stops)
        ppt = float(k.inputs.planned_production_minutes)
        actual = ActualKpis(oee=k.oee, availability=k.availability, performance=k.performance, quality=k.quality,
                            planned_production_minutes=ppt, good_count=k.inputs.good_count,
                            total_count=k.inputs.total_count)
        cnt = sum(p.good + p.scrap for p in line_ps)
        line_ideal = (sum(p.ideal_cycle_seconds * (p.good + p.scrap) for p in line_ps) / cnt if cnt
                      else sum(p.ideal_cycle_seconds for p in line_ps) / len(line_ps))
        perf = k.performance if k.performance and 0.05 <= k.performance <= 1 else None
    else:
        missing.append("No production counts in the window: cycle times, scrap and the actual OEE are unknown")
    keys = {str(k) for k, _ in machines}
    stations: list[Station] = []
    last = len(machines) - 1
    for idx, (key, mname) in enumerate(machines):
        key = str(key)
        mine = [p for p in in_win if p.machine_id == key]
        srcs: dict[str, str] = {}
        cnt = sum(p.good + p.scrap for p in mine)
        if mine:
            ideal = (sum(p.ideal_cycle_seconds * (p.good + p.scrap) for p in mine) / cnt if cnt
                     else sum(p.ideal_cycle_seconds for p in mine) / len(mine))
            src = "data: this machine's production rows"
        elif line_ideal is not None:
            ideal, src = line_ideal, "data: the line's production rows"
        else:
            ideal, src = DEFAULT_CYCLE_SECONDS, "default: no production data"
            missing.append(f"Cycle time for {mname} (placeholder {DEFAULT_CYCLE_SECONDS:g} s)")
        cycle = ideal / perf if perf else ideal
        srcs["cycle_seconds"] = (f"{src}; ideal {ideal:g} s / performance {perf:.3f}" if perf and src.startswith("data")
                                 else src)
        if cnt:
            scrap = sum(p.scrap for p in mine) / cnt
            srcs["scrap_rate"] = "data: this machine's production rows"
        elif idx == last and not any(p.machine_id for p in in_win) and actual and actual.total_count:
            scrap = (actual.total_count - actual.good_count) / actual.total_count
            srcs["scrap_rate"] = "data: the line's counts (scrap counted at the end of the line)"
        else:
            scrap = 0.0
            srcs["scrap_rate"] = "default: 0"
        own = [s for s in unplanned if s.machine_id == key]
        op_hours = max(ppt - _union_min(own, lo, hi), 1.0) / 60 if ppt else (hi - lo) / 3600
        srcs["stops"] = (f"data: {len(own)} unplanned stops in {days:g} days" if own
                         else "data: no unplanned stops recorded")
        stations.append(Station(key=key, name=str(mname)[:200], cycle_seconds=round(cycle, 3),
                                scrap_rate=round(min(scrap, 0.99), 6), stops=_modes(own, lo, hi, op_hours),
                                sources=srcs))
    other = [s for s in unplanned if s.machine_id and s.machine_id not in keys]
    if other:
        missing.append(f"{len(other)} stops of machines not in the order were left out")
    line_stops = _modes([s for s in unplanned if not s.machine_id], lo, hi, (ppt or (hi - lo) / 60) / 60)
    if len(stations) > 1:
        missing.append("Buffer sizes between stations (0 = no buffer until you enter them)")
    week = round(ppt * 7 / days, 3) if ppt and days > 0 else 2400.0
    if not ppt:
        missing.append("Planned production minutes per week (placeholder 2400)")
    return LineModel(line_id=line_id, name=name[:200], stations=stations, buffers=[0] * (len(stations) - 1),
                     line_stops=line_stops, ideal_cycle_seconds=round(line_ideal or stations[0].cycle_seconds, 6),
                     planned_minutes_per_week=min(week, 10080.0),
                     window=ModelWindow(start=start, end=end, days=round(days, 4)), actual=actual, missing=missing)


# ---- calibration ---------------------------------------------------------------------------

class Calibration(_Frozen):
    status: Literal["calibrated", "not_calibrated", "no_data"]
    actual_oee: Optional[float]
    simulated_oee: Optional[Stat]
    deviation_points: Optional[float] = Field(description="Simulated median minus actual, OEE points")
    tolerance_points: float
    within_range: Optional[bool] = Field(description="Actual OEE inside the simulated P10-P90")
    message: str
    horizon_minutes: Optional[float]
    replications: int
    seed: int
    model_version: str
    engine_version: str = ENGINE_VERSION
    source: str = LINE_SIM_SOURCE


def calibrate(m: LineModel, *, replications: int = 20, seed: int = 1,
              tolerance_points: float = DEFAULT_TOLERANCE_POINTS) -> Calibration:
    """Replay the window the model was built from: the simulated median OEE must be within the tolerance of
    the actual OEE, else the model is flagged not calibrated."""
    mv = model_version(m)
    if m.actual is None or m.actual.oee is None or not m.actual.planned_production_minutes:
        return Calibration(status="no_data", actual_oee=None, simulated_oee=None, deviation_points=None,
                           tolerance_points=tolerance_points, within_range=None, horizon_minutes=None,
                           message="No actual OEE to replay: import production counts and stops for the line.",
                           replications=replications, seed=seed, model_version=mv)
    horizon = min(m.actual.planned_production_minutes, MAX_HORIZON_MINUTES)
    r = simulate(m, horizon_minutes=horizon, replications=replications, seed=seed)
    dev = round((r.oee.p50 - m.actual.oee) * 100, 2)
    ok = abs(dev) <= tolerance_points
    within = r.oee.p10 - _EPS <= m.actual.oee <= r.oee.p90 + _EPS
    msg = (f"Replaying {horizon:g} planned minutes: simulated OEE {_pct(r.oee.p50)} vs actual "
           f"{_pct(m.actual.oee)} ({dev:+.1f} points, tolerance {tolerance_points:g}). ")
    msg += ("Calibrated." if ok else
            "Not calibrated: check cycle times, stop rates and buffers before trusting what-ifs.")
    return Calibration(status="calibrated" if ok else "not_calibrated", actual_oee=m.actual.oee, simulated_oee=r.oee,
                       deviation_points=dev, tolerance_points=tolerance_points, within_range=within, message=msg,
                       horizon_minutes=horizon, replications=replications, seed=seed, model_version=mv)


__all__ = [
    "ActualKpis", "Bottleneck", "Calibration", "Change", "CompareResult", "DEFAULT_TOLERANCE_POINTS",
    "ENGINE_VERSION", "LINE_SIM_SOURCE", "LineModel", "LineSimInputError", "MAX_HORIZON_MINUTES",
    "MAX_REPLICATIONS", "ModelWindow", "SimResult", "Stat", "Station", "StationStats", "StopMode", "apply_changes",
    "build_model", "calibrate", "compare", "model_version", "payback_inputs_from_sim", "percentile", "simulate",
    "validate_model",
]
