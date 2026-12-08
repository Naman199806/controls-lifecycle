"""rules.spc: control limits, Western Electric / Nelson rules, capability, out-of-spec events.
Deterministic: every flag cites its rule and the samples that triggered it."""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone

import pytest

from rules.spc import (
    MIN_BASELINE, RULES, Spec, analyze, capability, individuals_limits,
)

T0 = datetime(2026, 11, 2, 8, 0, tzinfo=timezone.utc)


def pts(values):
    return [(T0 + timedelta(minutes=i), float(v)) for i, v in enumerate(values)]


# A stable baseline: alternates around 10 with moving range 0.2 -> sigma = 0.2 / 1.128.
STABLE = [10.1, 9.9] * 15
SIGMA = 0.2 / 1.128


def rules_hit(result):
    return sorted({f.rule_id for f in result.flags})


# ---- limits ----------------------------------------------------------------------------------

def test_individuals_limits_use_moving_range_over_d2():
    lim = individuals_limits(STABLE)
    assert lim.center == pytest.approx(10.0)
    assert lim.sigma == pytest.approx(SIGMA)
    assert lim.ucl == pytest.approx(10 + 3 * SIGMA) and lim.lcl == pytest.approx(10 - 3 * SIGMA)
    assert lim.method == "individuals_mr"


def test_stable_series_is_in_control():
    r = analyze(pts(STABLE * 2))
    assert r.status == "in_control" and r.flags == [] and r.spec_events == []
    assert r.baseline.start == 0 and r.baseline.end == 30 and r.baseline.n == 30


# ---- each rule -------------------------------------------------------------------------------

def test_rule_1_point_beyond_3_sigma_cites_the_sample():
    values = STABLE + [10.1, 9.9, 11.0, 10.1, 9.9]
    r = analyze(pts(values))
    f = [x for x in r.flags if x.rule_id == "nelson_1"]
    assert len(f) == 1
    assert f[0].indices == (32,) and f[0].direction == "high"
    assert f[0].start_ts == T0 + timedelta(minutes=32) and f[0].end_ts == f[0].start_ts
    assert "Nelson" in f[0].citation.source and "Western Electric" in f[0].citation.source
    assert r.status == "drifting"


def test_rule_1_consecutive_points_merge_into_one_flag():
    values = STABLE + [8.0, 8.0, 10.0, 8.0]
    f = [x for x in analyze(pts(values)).flags if x.rule_id == "nelson_1"]
    assert [x.indices for x in f] == [(30, 31), (33,)]
    assert all(x.direction == "low" for x in f)


def test_rule_2_nine_on_one_side():
    values = STABLE + [10.05] * 9
    r = analyze(pts(values))
    f = [x for x in r.flags if x.rule_id == "nelson_2"]
    assert len(f) == 1 and f[0].indices == tuple(range(30, 39)) and f[0].direction == "high"
    assert "nelson_1" not in rules_hit(r)


def test_rule_2_eight_is_not_enough():
    values = STABLE + [10.05] * 8 + [9.9]
    assert "nelson_2" not in rules_hit(analyze(pts(values)))


def test_rule_3_six_steadily_increasing():
    values = STABLE + [9.9, 9.92, 9.94, 9.96, 9.98, 10.0]
    f = [x for x in analyze(pts(values)).flags if x.rule_id == "nelson_3"]
    assert len(f) == 1 and f[0].indices == tuple(range(30, 36)) and f[0].direction == "up"


def test_rule_3_decreasing_and_ties_break_the_run():
    down = STABLE + [10.0, 9.98, 9.96, 9.94, 9.92, 9.9]
    assert [x.direction for x in analyze(pts(down)).flags if x.rule_id == "nelson_3"] == ["down"]
    tie = STABLE + [9.9, 9.92, 9.94, 9.94, 9.96, 9.98]
    assert "nelson_3" not in rules_hit(analyze(pts(tie)))


def test_rule_5_two_of_three_beyond_2_sigma():
    hi = 10 + 2.5 * SIGMA
    values = STABLE + [hi, 10.0, hi]
    f = [x for x in analyze(pts(values)).flags if x.rule_id == "nelson_5"]
    assert len(f) == 1 and f[0].indices == (30, 31, 32) and f[0].direction == "high"


def test_rule_6_four_of_five_beyond_1_sigma():
    lo = 10 - 1.5 * SIGMA
    values = STABLE + [lo, lo, 10.0, lo, lo]
    f = [x for x in analyze(pts(values)).flags if x.rule_id == "nelson_6"]
    assert len(f) == 1 and f[0].indices == (30, 31, 32, 33, 34) and f[0].direction == "low"


def test_every_rule_has_a_citation_and_description():
    assert {"nelson_1", "nelson_2", "nelson_3", "nelson_5", "nelson_6"} <= set(RULES)
    for rid, rule in RULES.items():
        assert rule.rule_id == rid and rule.title and rule.source and rule.description


# ---- drift scenario --------------------------------------------------------------------------

def test_slow_drift_is_flagged_and_dated():
    wiggle = [0.1, -0.1, 0.05, -0.05]
    base = [10 + wiggle[i % 4] for i in range(30)]
    drift = [10 + 0.02 * i + wiggle[i % 4] for i in range(60)]
    r = analyze(pts(base + drift), spec=Spec(lsl=9.0, usl=10.8, target=10.0))
    assert r.status == "out_of_spec"
    assert {"nelson_1", "nelson_2"} <= set(rules_hit(r))
    first = min(f.start_index for f in r.flags)
    assert first >= 30
    ev = r.spec_events
    assert ev and all(e.kind == "above_usl" for e in ev)
    assert all(e.peak > 10.8 for e in ev)
    assert ev[0].start_index > first        # SPC warned before the part went out of spec


# ---- baseline --------------------------------------------------------------------------------

def test_explicit_baseline_window():
    values = [50.0] * 5 + STABLE
    r = analyze(pts(values), baseline=(5, 35))
    assert r.baseline.start == 5 and r.limits.center == pytest.approx(10.0)
    assert [f.indices for f in r.flags if f.rule_id == "nelson_1"] == [(0, 1, 2, 3, 4)]


def test_separate_baseline_values():
    r = analyze(pts([10.0, 10.1, 9.9]), baseline_values=STABLE)
    assert r.baseline.n == 30 and r.baseline.start is None and r.status == "in_control"


def test_bad_baseline_window():
    with pytest.raises(ValueError):
        analyze(pts(STABLE), baseline=(10, 5))


def test_too_little_data_gives_insufficient_data_but_spec_still_checked():
    r = analyze(pts([1.0] * (MIN_BASELINE - 1)))
    assert r.status == "insufficient_data" and r.limits is None and r.flags == []
    r = analyze(pts([1.0, 5.0]), spec=Spec(usl=4.0))
    assert r.status == "out_of_spec" and r.spec_events[0].indices == (1,)


def test_flat_baseline_has_no_sigma():
    r = analyze(pts([5.0] * 40))
    assert r.status == "insufficient_data" and "variation" in r.note


def test_empty_series():
    r = analyze([])
    assert r.status == "insufficient_data" and r.n == 0


# ---- spec events and capability -------------------------------------------------------------

def test_out_of_spec_runs_become_events_with_peaks():
    values = STABLE + [10.0, 12.0, 13.0, 10.0, 7.0, 10.0]
    r = analyze(pts(values), spec=Spec(lsl=8.0, usl=11.0))
    kinds = [(e.kind, e.indices, e.peak) for e in r.spec_events]
    assert kinds == [("above_usl", (31, 32), 13.0), ("below_lsl", (34,), 7.0)]
    assert r.spec_events[0].limit == 11.0
    assert r.spec_events[0].start_ts == T0 + timedelta(minutes=31)
    assert r.spec_events[0].end_ts == T0 + timedelta(minutes=32)


def test_capability_two_sided_and_one_sided():
    c = capability(mean=10.0, sigma_within=0.5, sigma_overall=1.0, mean_overall=10.0,
                   spec=Spec(lsl=8.5, usl=12.0))
    assert c.cpk == pytest.approx(1.0) and c.ppk == pytest.approx(0.5)
    assert c.cp == pytest.approx(3.5 / 3.0)
    one = capability(mean=10.0, sigma_within=0.5, sigma_overall=0.5, mean_overall=10.0, spec=Spec(usl=11.5))
    assert one.cpk == pytest.approx(1.0) and one.cp is None
    assert capability(mean=1, sigma_within=0, sigma_overall=0, mean_overall=1, spec=Spec(usl=2)).cpk is None


def test_analyze_reports_cpk_from_baseline():
    r = analyze(pts(STABLE), spec=Spec(lsl=9.0, usl=11.0))
    assert r.capability.cpk == pytest.approx(1.0 / (3 * SIGMA))
    assert r.capability.source


def test_spec_validation():
    with pytest.raises(ValueError):
        Spec(lsl=2, usl=1)
    with pytest.raises(ValueError):
        Spec()


def test_non_finite_values_are_refused():
    with pytest.raises(ValueError):
        analyze(pts([1.0, math.nan]))


def test_deterministic():
    rnd = random.Random(3)
    values = [rnd.gauss(0, 1) for _ in range(500)]
    a = analyze(pts(values), spec=Spec(lsl=-2.5, usl=2.5))
    b = analyze(pts(values), spec=Spec(lsl=-2.5, usl=2.5))
    assert a == b


def test_large_series_is_fast_enough():
    rnd = random.Random(5)
    values = [rnd.gauss(0, 1) for _ in range(100_000)]
    r = analyze(pts(values), spec=Spec(lsl=-3, usl=3))
    assert r.n == 100_000 and r.limits is not None
