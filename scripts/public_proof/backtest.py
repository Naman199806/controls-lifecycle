"""Walk-forward backtest of the expected back-up time (brief 152) on stops the app never saw being written.

For each stop, in time order per machine, ask the app for its estimate at the moment the stop started, then compare
with how long the stop really lasted. Next to it, a naive baseline: the median of every earlier stop on the same
machine, any fault (and its 75th percentile as the upper bound). Both may only use stops that started before the
one being estimated; the walk checks what the app says it used and counts any stop that started at or after the
estimate (a leak) or had not ended yet.

Metrics, per machine and overall:
* median absolute error, minutes: median over estimated stops of |estimate - actual|;
* upper-bound coverage: share of actual durations at or under the stated upper bound. The app states a range
  "25 to 75th percentile", so its upper bound is the 75th percentile of the past stops it used.
"""
from __future__ import annotations

import bisect
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Iterable, Optional, Sequence

from rules.back_up_time import quantile


@dataclass(frozen=True)
class WalkStop:
    ref: str
    machine: str
    fault: Optional[str]
    start: datetime
    end: datetime

    @property
    def minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60.0


@dataclass(frozen=True)
class AppEstimate:
    median: Optional[float]                 # None: "Not enough history yet."
    upper: Optional[float]                  # the stated upper bound (75th percentile)
    basis: str
    count: int
    used_latest_start: Optional[datetime]   # newest past stop the app says it used
    used_latest_end: Optional[datetime]


@dataclass(frozen=True)
class Outcome:
    stop: WalkStop
    actual: float
    app: AppEstimate
    baseline_median: Optional[float]
    baseline_upper: Optional[float]
    baseline_count: int
    baseline_used_latest_start: Optional[datetime]

    @property
    def used_started_after(self) -> bool:
        t = self.app.used_latest_start
        return t is not None and t >= self.stop.start

    @property
    def used_still_running(self) -> bool:
        t = self.app.used_latest_end
        return t is not None and t > self.stop.start


Estimator = Callable[[WalkStop], AppEstimate]


def walk(stops: Iterable[WalkStop], estimate: Estimator, *, actual: Optional[Callable[[WalkStop], float]] = None,
         include: Optional[set[str]] = None) -> list[Outcome]:
    """Every stop, in (machine, start, ref) order. ``actual`` gives the true duration (default: end - start).
    ``include``: estimate only these refs (a sample); every stop still enters the history of later ones."""
    ordered = sorted(stops, key=lambda s: (s.machine, s.start, s.ref))
    out: list[Outcome] = []
    earlier: dict[str, list[float]] = defaultdict(list)       # sorted minutes of stops that started before
    pending: dict[str, list[WalkStop]] = defaultdict(list)    # same machine, not yet added (same start as current)
    latest: dict[str, datetime] = {}
    for s in ordered:
        q = pending[s.machine]
        keep = []
        for p in q:
            if p.start < s.start:
                bisect.insort(earlier[s.machine], actual(p) if actual else p.minutes)
                latest[s.machine] = max(latest.get(s.machine, p.start), p.start)
            else:
                keep.append(p)
        pending[s.machine] = keep
        if include is not None and s.ref not in include:
            pending[s.machine].append(s)
            continue
        hist = earlier[s.machine]
        bm = quantile(hist, 0.5) if hist else None
        bu = quantile(hist, 0.75) if hist else None
        out.append(Outcome(stop=s, actual=actual(s) if actual else s.minutes, app=estimate(s), baseline_median=bm,
                           baseline_upper=bu, baseline_count=len(hist),
                           baseline_used_latest_start=latest.get(s.machine) if hist else None))
        pending[s.machine].append(s)
    return out


def _metrics(pairs: Sequence[tuple[float, float, float]]) -> dict[str, Optional[float]]:
    """(estimate, upper, actual) -> median absolute error and upper-bound coverage."""
    if not pairs:
        return {"median_abs_error_minutes": None, "upper_bound_coverage": None}
    errs = [abs(e - a) for e, _, a in pairs]
    covered = sum(1 for _, u, a in pairs if a <= u + 1e-9)
    return {"median_abs_error_minutes": round(statistics.median(errs), 2),
            "upper_bound_coverage": round(covered / len(pairs), 4)}


def summarize(outcomes: Sequence[Outcome]) -> dict:
    est = [o for o in outcomes if o.app.median is not None and o.app.upper is not None]
    base_all = [o for o in outcomes if o.baseline_median is not None]
    return {
        "stops": len(outcomes),
        "estimated": len(est),
        "not_enough_history": len(outcomes) - len(est),
        "actual_median_minutes": round(statistics.median([o.actual for o in outcomes]), 2) if outcomes else None,
        "app": _metrics([(o.app.median, o.app.upper, o.actual) for o in est]),  # type: ignore[misc]
        "baseline_same_stops": _metrics([(o.baseline_median, o.baseline_upper, o.actual) for o in est
                                         if o.baseline_median is not None]),  # type: ignore[misc]
        "baseline_all_stops": {**_metrics([(o.baseline_median, o.baseline_upper, o.actual)  # type: ignore[misc]
                                           for o in base_all]), "estimated": len(base_all)},
        "basis": dict(sorted(Counter(o.app.basis for o in outcomes).items())),
        "leaks": {"used_started_after": sum(o.used_started_after for o in outcomes),
                  "used_still_running": sum(o.used_still_running for o in outcomes)},
    }


def summarize_by_machine(outcomes: Sequence[Outcome]) -> dict[str, dict]:
    by: dict[str, list[Outcome]] = defaultdict(list)
    for o in outcomes:
        by[o.stop.machine].append(o)
    return {m: summarize(sorted(v, key=lambda o: (o.stop.start, o.stop.ref))) for m, v in sorted(by.items())}


def sample(refs: Iterable[str], n: int, seed: str) -> set[str]:
    """A fixed random sample of ``n`` refs (all of them when there are fewer): same seed, same sample, every run."""
    import random

    pool = sorted(set(refs), key=lambda r: (len(r), r))
    return set(pool) if len(pool) <= n else set(random.Random(seed).sample(pool, n))


__all__ = ["sample", "AppEstimate", "Outcome", "WalkStop", "quantile", "summarize", "summarize_by_machine", "walk"]
