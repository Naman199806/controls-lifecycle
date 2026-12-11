"""Brief 160: the walk-forward backtest of expected back-up time (no leakage, metrics, the naive baseline)."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.public_proof import backtest as bk  # noqa: E402

T0 = datetime(2021, 3, 1, 8, 0, tzinfo=timezone.utc)


def stop(i: int, minutes: float, machine: str = "s_1", fault: str = "A_1", gap_h: float = 1.0) -> bk.WalkStop:
    start = T0 + timedelta(hours=gap_h * i)
    return bk.WalkStop(ref=f"{machine}-{i}", machine=machine, fault=fault, start=start,
                       end=start + timedelta(minutes=minutes))


def history_estimator(all_stops):
    """A stand-in for the app: median and 75th percentile of the same machine + fault seen before ``at``
    (it sees the whole list, so the walk's rule 'only earlier stops' is what the test checks)."""
    seen = []

    def est(s: bk.WalkStop) -> bk.AppEstimate:
        seen.append(s)
        used = [x for x in all_stops if x.machine == s.machine and x.fault == s.fault and x.start < s.start]
        if len(used) < 3:
            return bk.AppEstimate(None, None, "none", 0, None, None)
        mins = sorted(x.minutes for x in used)
        return bk.AppEstimate(bk.quantile(mins, 0.5), bk.quantile(mins, 0.75), "machine_fault", len(used),
                              max(x.start for x in used), max(x.end for x in used))
    return est, seen


def test_each_stop_is_estimated_at_its_own_start_in_time_order():
    stops = [stop(i, 10) for i in (3, 1, 0, 2)]
    est, seen = history_estimator(stops)
    out = bk.walk(stops, est)
    assert [o.stop.ref for o in out] == ["s_1-0", "s_1-1", "s_1-2", "s_1-3"]
    assert [s.ref for s in seen] == ["s_1-0", "s_1-1", "s_1-2", "s_1-3"]


def test_baseline_uses_only_stops_that_started_before():
    stops = [stop(0, 10), stop(1, 20), stop(2, 30), stop(3, 1000)]
    est, _ = history_estimator(stops)
    out = bk.walk(stops, est)
    assert out[0].baseline_median is None                       # nothing earlier
    assert out[1].baseline_median == 10
    assert out[3].baseline_median == 20                         # 10, 20, 30: never its own 1000
    assert all(o.baseline_used_latest_start is None or o.baseline_used_latest_start < o.stop.start for o in out)


def test_two_stops_starting_at_the_same_moment_do_not_see_each_other():
    a = bk.WalkStop("a", "s_1", "A_1", T0, T0 + timedelta(minutes=5))
    b = bk.WalkStop("b", "s_1", "A_1", T0, T0 + timedelta(minutes=50))
    out = bk.walk([a, b], lambda s: bk.AppEstimate(None, None, "none", 0, None, None))
    assert [o.baseline_median for o in out] == [None, None]


def test_leak_check_counts_estimates_that_used_a_later_or_unfinished_stop():
    s = stop(5, 10)
    bad = bk.walk([s], lambda x: bk.AppEstimate(7.0, 9.0, "machine_fault", 3, x.start, x.start + timedelta(minutes=1)))
    assert bad[0].used_started_after and bad[0].used_still_running
    ok = bk.walk([s], lambda x: bk.AppEstimate(7.0, 9.0, "machine_fault", 3, x.start - timedelta(hours=1),
                                               x.start - timedelta(minutes=30)))
    assert not ok[0].used_started_after and not ok[0].used_still_running


def test_summary_median_error_coverage_and_baseline_side_by_side():
    stops = [stop(i, m) for i, m in enumerate([10, 10, 10, 10, 40, 10])]
    est, _ = history_estimator(stops)
    out = bk.walk(stops, est)
    s = bk.summarize(out)
    # estimates exist from the 4th stop on: stop 3 (10 min, est 10, p75 10), 4 (40, est 10, p75 10), 5 (10, 10, 10)
    assert (s["stops"], s["estimated"], s["not_enough_history"]) == (6, 3, 3)
    assert s["app"]["median_abs_error_minutes"] == 0.0
    assert s["app"]["upper_bound_coverage"] == round(2 / 3, 4)
    # the naive baseline on the same 3 stops: median of all earlier stops on the machine (10, 10, 10)
    assert s["baseline_same_stops"]["median_abs_error_minutes"] == 0.0
    assert s["baseline_same_stops"]["upper_bound_coverage"] == round(2 / 3, 4)
    assert s["leaks"] == {"used_started_after": 0, "used_still_running": 0}
    assert s["basis"] == {"machine_fault": 3, "none": 3}


def test_summary_by_machine_splits_and_is_deterministic():
    stops = [stop(i, 5 + i, "s_1") for i in range(5)] + [stop(i, 3, "s_2", "A_9") for i in range(5)]
    est, _ = history_estimator(stops)
    a = bk.summarize_by_machine(bk.walk(stops, est))
    b = bk.summarize_by_machine(bk.walk(list(reversed(stops)), est))
    assert list(a) == ["s_1", "s_2"] and a == b
    assert a["s_2"]["app"]["median_abs_error_minutes"] == 0.0


def test_a_sample_estimates_only_some_stops_but_all_stops_are_history():
    stops = [stop(i, 10 * (i + 1)) for i in range(6)]
    calls = []
    out = bk.walk(stops, lambda s: calls.append(s.ref) or bk.AppEstimate(None, None, "none", 0, None, None),
                  include={"s_1-5"})
    assert calls == ["s_1-5"] and [o.stop.ref for o in out] == ["s_1-5"]
    assert out[0].baseline_count == 5 and out[0].baseline_median == 30      # 10..50: unsampled stops still count


def test_the_sample_is_fixed_by_its_seed():
    refs = [str(i) for i in range(5000)]
    a, b = bk.sample(refs, 2000, "seed:s_1"), bk.sample(list(reversed(refs)), 2000, "seed:s_1")
    assert a == b and len(a) == 2000 and a != bk.sample(refs, 2000, "seed:s_2")
    assert bk.sample(refs[:10], 2000, "x") == set(refs[:10])
