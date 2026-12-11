"""Brief 164: walk-forward backtest of expected back-up time version 2 against version 1 and the naive baseline.

Same data and sample as brief 160: PIADE downtime intervals (Zenodo 10.5281/zenodo.7071747), one line per machine as
the 160 run imported them, a fixed random sample of 1,000 stops per machine (seed ``racklore-public-proof-160``),
each stop estimated at the moment it started (to the second, as the app stores it) from earlier stops only. The
actual is the dataset's own elapsed time. Reuses brief 160's reader (``convert.read_piade``) and walk
(``backtest.walk`` / ``summarize``), so the baseline and the leak checks are the ones 160 published.

No database: the rule is called directly with the history the API would read (the newest stops per back-off step,
like ``api.routes.back_up_time``), which gives version 1 the same numbers as 160's run through the app. For speed,
version 2's calibration pairs (each past stop re-estimated as of its own start) are computed once per machine as the
walk goes and passed in; a spot check re-runs the full rule on the whole history, from nothing, for a few stops per
machine and counts any difference (there must be none).

    python scripts/public_proof/backtest_v2.py --data .public-data       # writes docs/public-proof/back-up-time-v2.json
"""
from __future__ import annotations

import argparse
import bisect
import json
import sys
import time
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
for p in ("packages/parser/src", "packages/rules/src"):
    if str(ROOT / p) not in sys.path:
        sys.path.insert(0, str(ROOT / p))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rules import back_up_time as bt  # noqa: E402

from scripts.public_proof import backtest as bk  # noqa: E402
from scripts.public_proof import convert as cv  # noqa: E402

OUT = ROOT / "docs" / "public-proof" / "back-up-time-v2.json"
SEED = "racklore-public-proof-160"       # brief 160's sample, unchanged
SAMPLE_PER_MACHINE = 1000
SPOT_CHECKS_PER_MACHINE = 3
METHOD_VERSION = "back-up-time-v2-backtest-1"
COVERAGE_TARGET = bt.COVERAGE

# the variants reported next to the rule (each changes one thing; the rule is DEFAULT_V2)
VARIANTS: dict[str, bt.MethodV2] = {
    "v2": bt.DEFAULT_V2,
    "v2_no_recency": replace(bt.DEFAULT_V2, half_life_stops=None),
    "v2_uncalibrated_bound": replace(bt.DEFAULT_V2, calibrate=False),
    "v2_split_short": replace(bt.DEFAULT_V2, split_short=True),
}


def log(msg: str) -> None:
    print(f"[backtest_v2] {msg}", file=sys.stderr, flush=True)


def _second(t: datetime) -> datetime:
    return t.replace(microsecond=0)


class Machine:
    """One machine's stops (one line, as brief 160 imported PIADE), indexed for 'newest N before a moment'."""

    def __init__(self, name: str, stops: Sequence[cv.PiadeStop]) -> None:
        self.name = name
        # what the app stored: start and end to the second (convert.piade_stop_table)
        past = [bt.stop_log_stop(id=str(s.row), machine_id=name, machine=name, started_at=_second(s.start),
                                 ended_at=_second(s.end), fault_code=s.alarm, fixed_by=None, link=None) for s in stops]
        order = sorted(range(len(past)), key=lambda i: (past[i].started_at, past[i].ref))
        self.past = [past[i] for i in order]
        self.raw = [stops[i] for i in order]
        self.starts = [p.started_at for p in self.past]
        self.ends = [p.started_at + timedelta(minutes=p.minutes or 0.0) for p in self.past]
        self.by_fault: dict[Optional[str], list[int]] = {}
        for i, p in enumerate(self.past):
            self.by_fault.setdefault(bt.fault_key(p.fault_code), []).append(i)
        self.fault_starts = {f: [self.starts[i] for i in ix] for f, ix in self.by_fault.items()}
        self.walk = [bk.WalkStop(ref=str(r.row), machine=name, fault=r.alarm, start=_second(r.start),
                                 end=_second(r.start) + timedelta(milliseconds=r.elapsed_ms)) for r in self.raw]
        self.index = {p.ref: i for i, p in enumerate(self.past)}

    def _newest(self, idx: Optional[list[int]], starts: list[datetime], at: datetime, n: int, *, ended: bool) -> list[int]:
        """The newest ``n`` of ``idx`` that started before ``at`` (and, with ``ended``, had ended by it) in the
        12-month window (``idx`` None: every stop of the machine). Looks back a little further than ``n`` so a stop still running cannot hide one."""
        hi = bisect.bisect_left(starts, at)
        since = at - timedelta(days=bt.WINDOW_DAYS)
        got: list[int] = []
        j = hi - 1
        while j >= 0 and len(got) < n:
            i = j if idx is None else idx[j]
            if self.starts[i] < since:
                break
            if not ended or self.ends[i] <= at:
                got.append(i)
            j -= 1
        return got

    def history(self, fault: Optional[str], at: datetime, n: int, *, ended: bool) -> list[bt.PastStop]:
        """What the API reads for one estimate: the newest ``n`` per back-off step (here the line is the machine,
        so 'same fault on the line' is 'same machine and fault', and 'the line' is 'the machine')."""
        got = set(self._newest(None, self.starts, at, n, ended=ended))
        if fault in self.by_fault:
            got |= set(self._newest(self.by_fault[fault], self.fault_starts[fault], at, n, ended=ended))
        return [self.past[i] for i in got]


def old_estimator(m: Machine) -> Callable[[bk.WalkStop], bk.AppEstimate]:
    def est(w: bk.WalkStop) -> bk.AppEstimate:
        e = bt.estimate(machine_id=m.name, fault_code=w.fault, at=w.start,
                        stop_log=m.history(bt.fault_key(w.fault), w.start, bt.MAX_STOPS, ended=False))
        return bk.AppEstimate(e.median_minutes, e.p75_minutes, e.basis, e.count,
                              max((u.started_at for u in e.used), default=None),
                              max((m.ends[m.index[u.ref]] for u in e.used), default=None))
    return est


def points(m: Machine, method: bt.MethodV2) -> list[Optional[float]]:
    """Version 2's estimate for every stop of the machine as of its own start (the calibration pairs' estimates)."""
    flat = replace(method, calibrate=False)
    out: list[Optional[float]] = []
    for p in m.past:
        e = bt.estimate_v2(machine_id=m.name, fault_code=p.fault_code, at=p.started_at, method=flat,
                           stop_log=m.history(bt.fault_key(p.fault_code), p.started_at, method.max_stops, ended=True))
        out.append(e.median_minutes)
    return out


def calibration(m: Machine, pts: Sequence[Optional[float]], at: datetime, method: bt.MethodV2
                ) -> tuple[list[tuple[float, float]], Optional[datetime]]:
    """``rules.back_up_time.calibration_ratios`` for this machine, from the points computed once. Returns the pairs
    and the latest end among the stops calibrated on (for the leak check)."""
    targets = m._newest(None, m.starts, at, method.cal_stops, ended=True)
    targets.sort(key=lambda i: (m.past[i].started_at, m.past[i].ref), reverse=True)
    pairs = [(pts[i], float(m.past[i].minutes or 0.0)) for i in targets if pts[i] is not None]
    return pairs, max((m.ends[i] for i in targets), default=None)


def v2_estimator(m: Machine, method: bt.MethodV2, pts: Sequence[Optional[float]], leaks: dict[str, int]
                 ) -> Callable[[bk.WalkStop], bk.AppEstimate]:
    def est(w: bk.WalkStop) -> bk.AppEstimate:
        pairs, cal_end = calibration(m, pts, w.start, method) if method.calibrate else ([], None)
        e = bt.estimate_v2(machine_id=m.name, fault_code=w.fault, at=w.start, method=method,
                           stop_log=m.history(bt.fault_key(w.fault), w.start, method.max_stops, ended=True),
                           calibration=pairs if method.calibrate else None)
        if cal_end is not None and cal_end > w.start:
            leaks["calibration_used_still_running"] += 1
        return bk.AppEstimate(e.median_minutes, e.upper_minutes, e.basis, e.count,
                              max((u.started_at for u in e.used), default=None),
                              max((m.ends[m.index[u.ref]] for u in e.used), default=None))
    return est


def spot_check(m: Machine, sample_refs: Sequence[str], method: bt.MethodV2, fast: Callable[[bk.WalkStop], bk.AppEstimate],
               n: int) -> list[dict]:
    """The full rule, on the machine's whole history, from nothing (no trimming, no precomputed calibration)."""
    walk = {w.ref: w for w in m.walk}
    picks = sorted(sample_refs, key=lambda r: (len(r), r))
    picks = [picks[(k * len(picks)) // n] for k in range(n)] if len(picks) >= n else picks
    out = []
    for ref in picks:
        w = walk[ref]
        full = bt.estimate_v2(machine_id=m.name, fault_code=w.fault, at=w.start, method=method, stop_log=m.past)
        f = fast(w)
        out.append({"machine": m.name, "ref": ref, "same": (full.median_minutes, full.upper_minutes, full.count,
                                                            full.basis) == (f.median, f.upper, f.count, f.basis)})
    return out


def _metrics(rows: Sequence[tuple[float, float, float]]) -> dict:
    import statistics
    if not rows:
        return {"stops": 0}
    return {"stops": len(rows), "median_abs_error_minutes": round(statistics.median(abs(e - a) for e, _, a in rows), 3),
            "upper_bound_coverage": round(sum(a <= u + 1e-9 for _, u, a in rows) / len(rows), 4),
            "median_upper_bound_minutes": round(statistics.median(u for _, u, _ in rows), 2)}


def table(outcomes: dict[str, list[bk.Outcome]]) -> dict:
    """Per method: the metrics on every sampled stop all methods estimated (the same stops for each), and split
    into stops that lasted under a minute and the rest."""
    refs = None
    for oc in outcomes.values():
        got = {o.stop.ref for o in oc if o.app.median is not None and o.app.upper is not None and
               o.baseline_median is not None}
        refs = got if refs is None else refs & got
    first = next(iter(outcomes.values()))
    out: dict = {"baseline": {}}
    for part, keep in (("all", lambda a: True), ("under_1_min", lambda a: a < 1.0), ("1_min_or_more", lambda a: a >= 1.0)):
        out["baseline"][part] = _metrics([(o.baseline_median, o.baseline_upper, o.actual) for o in first
                                          if o.stop.ref in refs and keep(o.actual)])  # type: ignore[misc]
        for name, oc in outcomes.items():
            out.setdefault(name, {})[part] = _metrics([(o.app.median, o.app.upper, o.actual) for o in oc
                                                       if o.stop.ref in refs and keep(o.actual)])  # type: ignore[misc]
    return out


def verdict(overall: dict) -> dict:
    """Version 2 replaces version 1 only if it beats the baseline and version 1 on both numbers: a lower median
    absolute error, and an upper-bound coverage nearer the 80% target and not below theirs."""
    v2, base, old = overall["v2"]["all"], overall["baseline"]["all"], overall["v1"]["all"]
    err = v2["median_abs_error_minutes"] < min(base["median_abs_error_minutes"], old["median_abs_error_minutes"])
    gap = lambda r: abs(r["upper_bound_coverage"] - COVERAGE_TARGET)  # noqa: E731
    cov = (gap(v2) < min(gap(base), gap(old)) and
           v2["upper_bound_coverage"] >= max(base["upper_bound_coverage"], old["upper_bound_coverage"]))
    return {"wins_on_error": err, "wins_on_coverage": cov, "replaces_v1": err and cov,
            "rule": ("lower median absolute error than both the baseline and version 1, and an upper-bound coverage "
                     "nearer 80% than both and not below either")}


def run(data: Path, *, spot: int = SPOT_CHECKS_PER_MACHINE) -> dict:
    t0 = time.monotonic()
    got = cv.read_piade(data / "piade" / "raw_data.csv")
    by: dict[str, list[cv.PiadeStop]] = {}
    for s in got.stops:
        by.setdefault(s.machine, []).append(s)
    outcomes: dict[str, dict[str, list[bk.Outcome]]] = {}
    leaks = {name: {"calibration_used_still_running": 0} for name in VARIANTS}
    checks: list[dict] = []
    sample_info = {}
    for name, stops in sorted(by.items()):
        m = Machine(name, stops)
        chosen = bk.sample([w.ref for w in m.walk], SAMPLE_PER_MACHINE, f"{SEED}:{name}")
        sample_info[name] = {"stops": len(m.walk), "estimated_sample": len(chosen)}
        log(f"{name}: {len(m.walk)} stops, version 1 ({time.monotonic() - t0:.0f} s)")
        outcomes.setdefault(name, {})["v1"] = bk.walk(m.walk, old_estimator(m), include=chosen)
        pts_cache: dict[tuple, list[Optional[float]]] = {}
        for vname, method in VARIANTS.items():
            key = (method.half_life_stops, method.max_stops, method.bases)
            if key not in pts_cache:
                log(f"{name}: points for {vname} ({time.monotonic() - t0:.0f} s)")
                pts_cache[key] = points(m, method)
            fast = v2_estimator(m, method, pts_cache[key], leaks[vname])
            outcomes[name][vname] = bk.walk(m.walk, fast, include=chosen)
            if vname == "v2" and spot:
                checks += spot_check(m, sorted(chosen), method, fast, spot)
    merged = {k: [o for name in sorted(outcomes) for o in outcomes[name][k]] for k in ["v1", *VARIANTS]}
    overall = table(merged)
    result = {
        "method_version": METHOD_VERSION,
        "rule_versions": {"v1": bt.METHOD_VERSION, "v2": bt.METHOD_VERSION_V2},
        "dataset": "PIADE (Zenodo 10.5281/zenodo.7071747), downtime intervals, one line per machine (as brief 160)",
        "sample": {"per_machine": SAMPLE_PER_MACHINE, "seed": SEED, "machines": sample_info},
        "coverage_target": COVERAGE_TARGET,
        "methods": {
            "baseline": "Median of every earlier stop of the machine, any fault; upper bound its 75th percentile "
                        "(brief 160's naive baseline).",
            "v1": "rules.back_up_time.estimate (back-up-time-1): median of the newest 20 same machine and fault; "
                  "upper bound the 75th percentile.",
            "v2": "rules.back_up_time.estimate_v2 (back-up-time-2): " + bt.METHOD_V2,
            "v2_no_recency": "Version 2 with every stop weighing the same.",
            "v2_uncalibrated_bound": "Version 2 with the bound the plain 80th percentile of the stops used.",
            "v2_split_short": "Version 2 with separate calibration for estimates under and over a minute.",
        },
        "settings": {"half_life_stops": bt.HALF_LIFE_STOPS, "max_stops": bt.MAX_STOPS_V2, "cal_stops": bt.CAL_STOPS,
                     "min_cal": bt.MIN_CAL, "min_stops": bt.MIN_STOPS, "window_days": bt.WINDOW_DAYS,
                     "short_minutes": bt.SHORT_MINUTES},
        "compared_on": ("The sampled stops every method could estimate (the baseline needs one earlier stop, the "
                        "rules three)."),
        "overall": overall,
        "by_machine": {name: table(outcomes[name]) for name in sorted(outcomes)},
        "basis": {k: dict(sorted(bk.summarize(v)["basis"].items())) for k, v in merged.items()},
        "leaks": {k: {**bk.summarize(v)["leaks"], **(leaks.get(k) or {})} for k, v in merged.items()},
        "spot_check": {"stops": len(checks), "same_as_full_rule": sum(c["same"] for c in checks),
                       "different": [c for c in checks if not c["same"]]},
    }
    result["verdict"] = verdict(overall)
    log(f"done ({time.monotonic() - t0:.0f} s)")
    return result


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=ROOT / ".public-data")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--spot", type=int, default=SPOT_CHECKS_PER_MACHINE)
    a = ap.parse_args(argv)
    res = run(a.data, spot=a.spot)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    v = res["verdict"]
    log(f"wrote {a.out}: replaces v1 = {v['replaces_v1']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
