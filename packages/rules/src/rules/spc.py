"""Statistical process control for process parameters. Deterministic; no LLM, ever.

An individuals (X) control chart per parameter:
  * centre line and sigma from a baseline window; sigma = average moving range / d2 (d2 = 1.128 for n = 2)
  * control limits at centre +/- 3 sigma
  * Western Electric / Nelson run rules 1, 2, 3, 5 and 6 on every sample
  * out-of-spec events: runs of samples outside the spec limits (LSL / USL)
  * capability: Cp / Cpk from the baseline (within sigma), Pp / Ppk from all samples (overall sigma)

Every flag names its rule, cites the published source of that rule, and lists the samples (indices
and time span) that triggered it. A flag is a signal for a person to look at the process; it never
says a part is compatible or safe to install.
"""
from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

D2 = 1.128                       # bias constant for the moving range of 2 consecutive individuals
MIN_BASELINE = 10                # fewer baseline samples than this: no control limits
DEFAULT_BASELINE_N = 30          # baseline = first 30 samples unless a window is given
MAX_FLAGS = 1_000                # per analysis; later flags are counted, not listed

Status = Literal["in_control", "drifting", "out_of_spec", "insufficient_data"]
Direction = Literal["high", "low", "up", "down"]

NELSON_1984 = ("Nelson, L. S. (1984), 'The Shewhart Control Chart - Tests for Special Causes', "
               "Journal of Quality Technology 16(4), 237-239")
WECO_1956 = "Western Electric Co. (1956), Statistical Quality Control Handbook, section 1-B"
MONTGOMERY = ("Montgomery, D. C., Introduction to Statistical Quality Control, individuals control chart "
              "(sigma = average moving range / d2, d2 = 1.128)")
CAPABILITY_SOURCE = ("ISO 22514-2 / AIAG Statistical Process Control (SPC) reference manual: "
                     "Cpk = min(USL - mean, mean - LSL) / (3 sigma within); Ppk uses overall sigma")


@dataclass(frozen=True)
class RuleInfo:
    rule_id: str
    title: str
    description: str
    source: str


RULES: dict[str, RuleInfo] = {r.rule_id: r for r in (
    RuleInfo("nelson_1", "Point beyond a control limit",
             "One sample more than 3 sigma from the centre line.",
             f"{NELSON_1984}, test 1; {WECO_1956}, rule 1"),
    RuleInfo("nelson_2", "Run on one side of the centre line",
             "Nine samples in a row on the same side of the centre line.",
             f"{NELSON_1984}, test 2 (Western Electric uses eight)"),
    RuleInfo("nelson_3", "Trend",
             "Six samples in a row steadily increasing or steadily decreasing.",
             f"{NELSON_1984}, test 3"),
    RuleInfo("nelson_5", "Two of three beyond 2 sigma",
             "Two of three samples in a row more than 2 sigma from the centre line, same side.",
             f"{NELSON_1984}, test 5; {WECO_1956}, rule 2"),
    RuleInfo("nelson_6", "Four of five beyond 1 sigma",
             "Four of five samples in a row more than 1 sigma from the centre line, same side.",
             f"{NELSON_1984}, test 6; {WECO_1956}, rule 3"),
)}


@dataclass(frozen=True)
class Spec:
    """Spec limits in the parameter's own unit. At least one of LSL / USL."""
    lsl: Optional[float] = None
    usl: Optional[float] = None
    target: Optional[float] = None

    def __post_init__(self) -> None:
        if self.lsl is None and self.usl is None:
            raise ValueError("give at least one of LSL or USL")
        for v in (self.lsl, self.usl, self.target):
            if v is not None and not math.isfinite(v):
                raise ValueError("spec limits must be finite numbers")
        if self.lsl is not None and self.usl is not None and not self.lsl < self.usl:
            raise ValueError(f"LSL {self.lsl:g} must be below USL {self.usl:g}")
        if self.target is not None and ((self.lsl is not None and self.target < self.lsl)
                                        or (self.usl is not None and self.target > self.usl)):
            raise ValueError(f"target {self.target:g} is outside the spec limits")


@dataclass(frozen=True)
class ControlLimits:
    center: float
    sigma: float
    ucl: float
    lcl: float
    method: str = "individuals_mr"
    source: str = MONTGOMERY

    def zone(self, k: float) -> tuple[float, float]:
        return self.center - k * self.sigma, self.center + k * self.sigma


@dataclass(frozen=True)
class Baseline:
    start: Optional[int]          # index range [start, end) in the analysed samples; None = separate data
    end: Optional[int]
    n: int


@dataclass(frozen=True)
class Citation:
    rule_id: str
    source: str


@dataclass(frozen=True)
class SpcFlag:
    rule_id: str
    title: str
    direction: Direction
    start_index: int
    end_index: int                # inclusive
    start_ts: datetime
    end_ts: datetime
    citation: Citation

    @property
    def indices(self) -> tuple[int, ...]:
        return tuple(range(self.start_index, self.end_index + 1))


@dataclass(frozen=True)
class SpecEvent:
    kind: Literal["above_usl", "below_lsl"]
    limit: float
    start_index: int
    end_index: int                # inclusive
    start_ts: datetime
    end_ts: datetime
    peak: float                   # furthest value outside the limit

    @property
    def indices(self) -> tuple[int, ...]:
        return tuple(range(self.start_index, self.end_index + 1))


@dataclass(frozen=True)
class Capability:
    cp: Optional[float]
    cpk: Optional[float]
    pp: Optional[float]
    ppk: Optional[float]
    source: str = CAPABILITY_SOURCE


@dataclass(frozen=True)
class SpcResult:
    n: int
    status: Status
    baseline: Optional[Baseline]
    limits: Optional[ControlLimits]
    spec: Optional[Spec]
    capability: Optional[Capability]
    flags: list[SpcFlag] = field(default_factory=list)
    flags_truncated: int = 0
    spec_events: list[SpecEvent] = field(default_factory=list)
    note: str = ""


# ---- limits and capability -------------------------------------------------------------------

def individuals_limits(baseline: Sequence[float]) -> ControlLimits:
    """Centre line and 3-sigma limits of an individuals chart from baseline samples (>= 2)."""
    if len(baseline) < 2:
        raise ValueError("a baseline needs at least 2 samples")
    center = statistics.fmean(baseline)
    mr = statistics.fmean(abs(b - a) for a, b in zip(baseline, baseline[1:]))
    sigma = mr / D2
    return ControlLimits(center=center, sigma=sigma, ucl=center + 3 * sigma, lcl=center - 3 * sigma)


def _index(spec: Spec, mean: float, sigma: float) -> tuple[Optional[float], Optional[float]]:
    if not sigma > 0:
        return None, None
    sides = [x for x in ((spec.usl - mean) / (3 * sigma) if spec.usl is not None else None,
                         (mean - spec.lsl) / (3 * sigma) if spec.lsl is not None else None) if x is not None]
    potential = ((spec.usl - spec.lsl) / (6 * sigma)
                 if spec.usl is not None and spec.lsl is not None else None)
    return potential, min(sides)


def capability(*, mean: float, sigma_within: float, mean_overall: float, sigma_overall: float,
               spec: Spec) -> Capability:
    cp, cpk = _index(spec, mean, sigma_within)
    pp, ppk = _index(spec, mean_overall, sigma_overall)
    return Capability(cp=cp, cpk=cpk, pp=pp, ppk=ppk)


# ---- run rules -------------------------------------------------------------------------------

Span = tuple[int, int, Direction]


def _rule_1(x: Sequence[float], lim: ControlLimits) -> list[Span]:
    out: list[Span] = []
    for i, v in enumerate(x):
        if v > lim.ucl:
            out.append((i, i, "high"))
        elif v < lim.lcl:
            out.append((i, i, "low"))
    return out


def _rule_2(x: Sequence[float], lim: ControlLimits, run: int = 9) -> list[Span]:
    out: list[Span] = []
    start, side = 0, 0
    for i, v in enumerate(x):
        s = 1 if v > lim.center else -1 if v < lim.center else 0
        if s == 0 or s != side:
            start, side = i, s
        if side and i - start + 1 >= run:
            out.append((start, i, "high" if side > 0 else "low"))
    return out


def _rule_3(x: Sequence[float], run: int = 6) -> list[Span]:
    out: list[Span] = []
    start, trend = 0, 0
    for i in range(1, len(x)):
        t = 1 if x[i] > x[i - 1] else -1 if x[i] < x[i - 1] else 0
        if t == 0 or t != trend:
            start, trend = i - 1, t
        if trend and i - start + 1 >= run:
            out.append((start, i, "up" if trend > 0 else "down"))
    return out


def _k_of_m(x: Sequence[float], lim: ControlLimits, k: int, m: int, sigmas: float) -> list[Span]:
    lo, hi = lim.zone(sigmas)
    out: list[Span] = []
    for direction, beyond in (("high", [v > hi for v in x]), ("low", [v < lo for v in x])):
        count = 0
        for i, b in enumerate(beyond):
            count += b
            if i >= m:
                count -= beyond[i - m]
            if i >= m - 1 and count >= k:
                hits = [j for j in range(i - m + 1, i + 1) if beyond[j]]
                out.append((hits[0], hits[-1], direction))  # type: ignore[arg-type]
    return out


def _merge(spans: list[Span]) -> list[Span]:
    """Overlapping or touching spans of one rule and direction become one flag."""
    merged: list[Span] = []
    last: dict[str, int] = {}
    for start, end, d in sorted(spans):
        j = last.get(d)
        if j is not None and start <= merged[j][1] + 1:
            merged[j] = (merged[j][0], max(end, merged[j][1]), d)
        else:
            last[d] = len(merged)
            merged.append((start, end, d))
    return merged


def _spec_events(ts: Sequence[datetime], x: Sequence[float], spec: Spec) -> list[SpecEvent]:
    out: list[SpecEvent] = []
    i, n = 0, len(x)
    while i < n:
        kind = ("above_usl" if spec.usl is not None and x[i] > spec.usl
                else "below_lsl" if spec.lsl is not None and x[i] < spec.lsl else None)
        if kind is None:
            i += 1
            continue
        j = i
        out_of = (lambda v: v > spec.usl) if kind == "above_usl" else (lambda v: v < spec.lsl)  # noqa: E731
        while j + 1 < n and out_of(x[j + 1]):
            j += 1
        run = x[i:j + 1]
        out.append(SpecEvent(kind=kind, limit=spec.usl if kind == "above_usl" else spec.lsl,  # type: ignore[arg-type]
                             start_index=i, end_index=j, start_ts=ts[i], end_ts=ts[j],
                             peak=max(run) if kind == "above_usl" else min(run)))
        i = j + 1
    return out


# ---- analysis --------------------------------------------------------------------------------

def analyze(
    points: Sequence[tuple[datetime, float]],
    *,
    spec: Optional[Spec] = None,
    baseline: Optional[tuple[int, int]] = None,
    baseline_values: Optional[Sequence[float]] = None,
    baseline_n: int = DEFAULT_BASELINE_N,
) -> SpcResult:
    """Analyse time-ordered (timestamp, value) samples of one parameter.

    The baseline is `baseline_values` when given (e.g. a stored reference period), else the index
    window `baseline` = (start, end) of `points`, else the first `baseline_n` samples.
    """
    ts = [p[0] for p in points]
    x = [float(p[1]) for p in points]
    if any(not math.isfinite(v) for v in x):
        raise ValueError("samples must be finite numbers")
    events = _spec_events(ts, x, spec) if spec else []

    if baseline_values is not None:
        base = [float(v) for v in baseline_values]
        bl = Baseline(start=None, end=None, n=len(base))
    else:
        start, end = baseline if baseline is not None else (0, min(baseline_n, len(x)))
        if not 0 <= start <= end <= len(x):
            raise ValueError(f"baseline window {start}..{end} is outside the {len(x)} samples")
        base = x[start:end]
        bl = Baseline(start=start, end=end, n=len(base))

    def done(status: Status, note: str, limits=None, flags=(), truncated=0, cap=None) -> SpcResult:
        if events:
            status = "out_of_spec"
        return SpcResult(n=len(x), status=status, baseline=bl, limits=limits, spec=spec, capability=cap,
                         flags=list(flags), flags_truncated=truncated, spec_events=events, note=note)

    if len(base) < MIN_BASELINE:
        return done("insufficient_data", f"baseline has {len(base)} samples; control limits need {MIN_BASELINE}")
    limits = individuals_limits(base)
    cap = None
    if spec is not None and x:
        overall = statistics.stdev(x) if len(x) > 1 else 0.0
        cap = capability(mean=limits.center, sigma_within=limits.sigma, mean_overall=statistics.fmean(x),
                         sigma_overall=overall, spec=spec)
    if not limits.sigma > 0:
        return done("insufficient_data", "baseline has no variation; control limits cannot be set", cap=cap)

    spans = {
        "nelson_1": _rule_1(x, limits),
        "nelson_2": _rule_2(x, limits),
        "nelson_3": _rule_3(x),
        "nelson_5": _k_of_m(x, limits, 2, 3, 2.0),
        "nelson_6": _k_of_m(x, limits, 4, 5, 1.0),
    }
    flags = [
        SpcFlag(rule_id=rid, title=RULES[rid].title, direction=d, start_index=s, end_index=e,
                start_ts=ts[s], end_ts=ts[e], citation=Citation(rule_id=rid, source=RULES[rid].source))
        for rid, found in spans.items() for s, e, d in _merge(found)
    ]
    flags.sort(key=lambda f: (f.start_index, f.rule_id))
    truncated = max(0, len(flags) - MAX_FLAGS)
    return done("drifting" if flags else "in_control", "", limits=limits, flags=flags[:MAX_FLAGS],
                truncated=truncated, cap=cap)


__all__ = [
    "CAPABILITY_SOURCE", "D2", "DEFAULT_BASELINE_N", "MAX_FLAGS", "MIN_BASELINE", "RULES", "Baseline",
    "Capability", "Citation", "ControlLimits", "RuleInfo", "SpcFlag", "SpcResult", "Spec", "SpecEvent",
    "Status", "analyze", "capability", "individuals_limits",
]
