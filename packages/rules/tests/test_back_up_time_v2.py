"""Expected back-up time, version 2 (brief 164): no leakage, back-off order, recency, the calibrated bound.
Synthetic histories only (seeded pseudo-random draws where a distribution is needed); no database, no LLM."""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

import pytest

from rules import back_up_time as bt

NOW = datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc)


def stop(ref: str, minutes: float | None, *, start: datetime, machine="filler", fault="F004",
         source: bt.Source = "stop_log") -> bt.PastStop:
    return bt.PastStop(ref=f"{source}:{ref}", source=source, machine_id=machine, machine=machine.title(),
                       fault_code=fault, started_at=start, minutes=minutes)


def series(minutes, *, machine="filler", fault="F004", gap_h=2.0, end=NOW, tag="s") -> list[bt.PastStop]:
    """Stops in time order (oldest first), one every ``gap_h`` hours, the last one ending well before ``end``."""
    n = len(minutes)
    return [stop(f"{tag}{machine}-{fault}-{i}", m, start=end - timedelta(hours=gap_h * (n - i)), machine=machine,
                 fault=fault) for i, m in enumerate(minutes)]


def est(stop_log=(), work_orders=(), machine="filler", fault="F004", at=NOW, **kw) -> bt.EstimateV2:
    return bt.estimate_v2(machine_id=machine, fault_code=fault, at=at, stop_log=stop_log,
                          work_order_stops=work_orders, **kw)


# ---- the numbers ---------------------------------------------------------------------------------------

def test_weighted_median_and_recency_weights():
    assert bt.weighted_median([10, 20, 30], [1, 1, 1]) == 20
    assert bt.weighted_median([10, 20, 30], [5, 1, 1]) == 10
    assert bt.weighted_median([10, 20], [1, 1]) == 10            # the lower one reaches half first
    assert bt.recency_weights(3, 1.0) == [1.0, 0.5, 0.25]
    assert bt.recency_weights(2, None) == [1.0, 1.0]
    with pytest.raises(ValueError):
        bt.weighted_median([], [])


def test_recent_stops_count_more_than_old_ones():
    # 60 old stops of 30 min, then 40 recent stops of 5 min: equal weights say 30, recency says 5
    hist = series([30.0] * 60 + [5.0] * 40)
    assert est(hist, method=bt.MethodV2(half_life_stops=None)).median_minutes == 30
    assert est(hist).median_minutes == 5


def test_only_the_newest_max_stops_count():
    hist = series([100.0] * 10 + [4.0] * 5)
    e = est(hist, method=bt.MethodV2(max_stops=5, half_life_stops=None))
    assert e.count == 5 and e.median_minutes == 4


# ---- no leakage ----------------------------------------------------------------------------------------

def test_a_stop_still_running_at_the_moment_asked_never_counts():
    hist = series([10.0, 10.0, 10.0])
    running = stop("running", 500.0, start=NOW - timedelta(minutes=30))      # started before, ends after
    later = stop("later", 900.0, start=NOW + timedelta(minutes=1))
    same = stop("same", 900.0, start=NOW)
    e = est(hist + [running, later, same])
    assert e.count == 3 and e.median_minutes == 10
    assert all(s.started_at + timedelta(minutes=s.minutes) <= NOW for s in e.used)


def test_open_stops_and_stops_older_than_the_window_never_count():
    hist = series([10.0, 10.0, 10.0])
    old = stop("old", 999.0, start=NOW - timedelta(days=bt.WINDOW_DAYS + 1))
    open_ = stop("open", None, start=NOW - timedelta(days=2))
    assert est(hist + [old, open_]).count == 3


def test_calibration_uses_only_stops_ended_by_the_moment_and_each_only_its_own_past():
    rnd = random.Random(1)
    hist = series([rnd.expovariate(1 / 5) for _ in range(120)])
    base = est(hist)
    # a huge stop that starts after NOW (or is still running) must not move the number or the bound
    poison = [stop("p1", 10_000.0, start=NOW + timedelta(hours=1)),
              stop("p2", 10_000.0, start=NOW - timedelta(minutes=5))]
    e = est(hist + poison)
    assert (e.median_minutes, e.upper_minutes, e.calibrated_on) == (base.median_minutes, base.upper_minutes,
                                                                     base.calibrated_on)
    # and each calibration pair is estimated from stops that ended before that stop started
    pairs = bt.calibration_ratios(hist, machine_id="filler", at=NOW)
    first = hist[3]   # the oldest stop with 3 earlier ones: its estimate is the weighted median of hist[0:3]
    expected = bt.weighted_median([s.minutes for s in reversed(hist[:3])], bt.recency_weights(3, bt.HALF_LIFE_STOPS))
    assert pairs[-1] == (expected, first.minutes)


def test_calibration_passed_in_gives_the_same_result():
    rnd = random.Random(2)
    hist = series([rnd.expovariate(1 / 5) for _ in range(150)])
    pairs = bt.calibration_ratios(hist, machine_id="filler", at=NOW)
    assert est(hist) == est(hist, calibration=pairs)


# ---- back-off order ------------------------------------------------------------------------------------

def _tried(e):
    return [(t.basis, t.count) for t in e.tried]


def test_back_off_machine_fault_then_fault_then_machine_then_line():
    mf = series([10.0] * 3, machine="filler", fault="F004", tag="a")
    lf = series([20.0] * 3, machine="capper", fault="F004", tag="b")
    ma = series([30.0] * 3, machine="filler", fault="F999", tag="c")
    la = series([40.0] * 3, machine="labeler", fault="F777", tag="d")
    assert est(mf + lf + ma + la).basis == "machine_fault"
    e = est(mf[:2] + lf + ma + la)
    assert e.basis == "line_fault" and e.count == 5                # fault on any machine includes the filler's 2
    e = est(mf[:1] + lf[:1] + ma + la)
    assert e.basis == "machine_any_fault" and e.count == 4
    assert [(t.basis, t.source, t.count) for t in e.tried if t.source == "stop_log"] == [
        ("machine_fault", "stop_log", 1), ("line_fault", "stop_log", 2), ("machine_any_fault", "stop_log", 4)]
    e = est(mf[:1] + lf[:1] + la)
    assert e.basis == "line_any" and e.count == 5 and e.basis_label == "Any stop of this line"
    assert "any stop of this line" in " ".join(e.notes)
    e = est(mf[:1] + lf[:1])
    assert e.basis == "none" and e.median_minutes is None and e.sentence == bt.NOT_ENOUGH
    # specificity first (brief 167): at each step the stop log, then work orders, before the next step
    assert [(t.basis, t.source) for t in e.tried] == [
        (b, src) for b in ("machine_fault", "line_fault", "machine_any_fault", "line_any") for src in ("stop_log", "work_orders")]


def test_missing_machine_or_fault_skips_those_steps():
    hist = series([10.0] * 2, machine="capper")
    assert [t.basis for t in est(hist, machine=None).tried if t.source == "stop_log"] == ["line_fault", "line_any"]
    assert [t.basis for t in est(hist, fault=None, machine="capper").tried if t.source == "stop_log"] == [
        "machine_any_fault", "line_any"]


def test_stop_log_first_then_work_orders_never_mixed():
    log = series([10.0] * 2)
    wo = [replace_source(s) for s in series([50.0] * 3, tag="w")]
    e = est(log, wo, machine="filler")
    # two stop-log stops are fewer than 3 at every step, so the work orders answer, alone
    assert e.source == "work_orders" and {s.source for s in e.used} == {"work_orders"}


def test_a_more_specific_step_in_work_orders_beats_a_less_specific_one_in_the_stop_log():
    # the stop log only has stops of other faults on the line; work orders have 3 of this machine and fault
    log = series([10.0] * 5, machine="labeler", fault="F777", tag="l")
    wo = [replace_source(s) for s in series([50.0] * 3, tag="w")]
    e = est(log, wo, machine="filler")
    assert (e.basis, e.source, e.count) == ("machine_fault", "work_orders", 3)
    assert e.median_minutes == 50.0
    # when the stop log has enough at the same step, the stop log still wins
    e = est(series([10.0] * 3, tag="g") + log, wo, machine="filler")
    assert (e.basis, e.source) == ("machine_fault", "stop_log")
    # line-fault in work orders beats machine-any-fault in the stop log
    log2 = series([10.0] * 3, machine="filler", fault="F999", tag="m")
    wo2 = [replace_source(s) for s in series([60.0] * 3, machine="capper", fault="F004", tag="x")]
    e = est(log2, wo2, machine="filler")
    assert (e.basis, e.source) == ("line_fault", "work_orders")


def replace_source(s: bt.PastStop) -> bt.PastStop:
    from dataclasses import replace
    return replace(s, source="work_orders", ref=s.ref.replace("stop_log", "work_order"))


# ---- the calibrated bound ------------------------------------------------------------------------------

def test_bound_is_calibrated_to_80_percent_on_a_known_distribution():
    """Exponential stops, mean 6 min: the median is 6 ln 2 = 4.16 and the 80th percentile 6 ln 5 = 9.66. The rule's
    bound must sit near the true 80th percentile and cover about 80% of fresh stops from the same distribution."""
    rnd = random.Random(164)
    hist = series([rnd.expovariate(1 / 6) for _ in range(400)], gap_h=1)
    e = est(hist)
    assert e.calibrated_on == bt.CAL_STOPS
    assert e.median_minutes == pytest.approx(6 * math.log(2), rel=0.25)
    assert e.upper_minutes == pytest.approx(6 * math.log(5), rel=0.25)
    fresh = [rnd.expovariate(1 / 6) for _ in range(5000)]
    assert sum(x <= e.upper_minutes for x in fresh) / len(fresh) == pytest.approx(0.8, abs=0.06)
    assert e.sentence.startswith(f"Usually running again in about {bt.format_minutes(e.median_minutes)} (200 past")
    assert "8 in 10 within" in e.sentence


def test_walk_forward_coverage_is_near_80_percent_on_a_known_distribution():
    rnd = random.Random(7)
    hist = series([rnd.lognormvariate(1.0, 0.9) for _ in range(700)], gap_h=1)
    covered = n = 0
    for i in range(450, 700, 5):
        at = hist[i].started_at
        e = est(hist[:i], at=at)
        n += 1
        covered += hist[i].minutes <= e.upper_minutes
    assert covered / n == pytest.approx(0.8, abs=0.12)


def test_too_little_history_to_calibrate_falls_back_to_the_plain_80th_percentile_with_a_note():
    hist = series([10.0, 20.0, 30.0, 40.0, 50.0])
    e = est(hist)
    assert e.calibrated_on == 0
    assert e.upper_minutes == pytest.approx(bt.quantile([10, 20, 30, 40, 50], 0.8))
    assert any("calibrate" in n for n in e.notes)


def test_split_short_calibrates_short_and_long_estimates_separately():
    pairs = [(0.5, 0.5 * 1.1)] * 40 + [(10.0, 30.0)] * 40
    up_short, n_short = bt.upper_from_calibration(0.5, pairs, method=bt.MethodV2(split_short=True))
    up_long, n_long = bt.upper_from_calibration(10.0, pairs, method=bt.MethodV2(split_short=True))
    assert (n_short, n_long) == (40, 40)
    assert up_short == pytest.approx(0.55) and up_long == pytest.approx(30.0)
    assert bt.upper_from_calibration(0.5, pairs)[1] == 80


def test_short_stops_get_a_note():
    e = est(series([0.4] * 10))
    assert e.short_share == 1.0 and any("under a minute" in n for n in e.notes)


def test_version_2_names_itself_and_version_1_is_unchanged():
    hist = series([25.0, 30.0, 40.0, 40.0, 55.0, 60.0])
    e = est(hist)
    assert e.method_version == "back-up-time-2" and e.rule == bt.RULE
    old = bt.estimate(machine_id="filler", fault_code="F004", at=NOW, stop_log=hist)
    assert old.method_version == "back-up-time-1" and old.median_minutes == 40
