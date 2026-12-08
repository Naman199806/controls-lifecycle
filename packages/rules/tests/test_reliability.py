"""rules.reliability (brief 94): MTBF / MTTR, Weibull-lite with a minimum sample, PM interval recommendations.
Synthetic failure histories only."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import pytest

from rules.reliability import (
    MIN_FAILURES_FOR_ADD, MIN_INTERVALS_FOR_SHAPE, POLICY_VERSION, SOURCE, FailureRecord, PmTaskRef,
    ReliabilityInputError, infer_interval_days, recommend_for_machine, recommend_for_task, reliability_stats,
    task_covers, weibull_fit,
)

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
END = datetime(2026, 12, 1, tzinfo=timezone.utc)


def fails(days, *, code="E-1", repair=30.0, source="incident"):
    out, t = [], T0
    for i, d in enumerate(days):
        t = t + timedelta(days=d)
        out.append(FailureRecord(at=t, repair_minutes=repair, fault_code=code, source=source, ref=f"r{i}",
                                 label=f"Failure {i}"))
    return out


def task(**kw):
    d = dict(id="t1", title="Replace bearing", kind="replacement", interval_days=60, failure_mode="Bearing wear",
             fault_codes=["E-1"])
    d.update(kw)
    return PmTaskRef(**d)


# ---- MTBF / MTTR -----------------------------------------------------------------------------

def test_stats_mtbf_mttr_and_intervals():
    f = fails([10, 20, 30, 40], repair=60)
    st = reliability_stats(f, T0, END)
    assert st.failures == 4 and st.data_status == "ok"
    assert st.intervals_days == [20.0, 30.0, 40.0]
    window_h = (END - T0).total_seconds() / 3600
    assert st.operating_hours == pytest.approx(window_h - 4)            # 4 x 60 min repair
    assert st.mtbf_hours == pytest.approx((window_h - 4) / 4)
    assert st.mttr_minutes == pytest.approx(60)


def test_stats_without_failures_is_honest():
    st = reliability_stats([], T0, END)
    assert st.failures == 0 and st.mtbf_hours is None and st.mttr_minutes is None
    assert st.data_status == "not_enough_data" and "not enough data" in st.message.lower()


def test_stats_ignore_failures_outside_window_and_unknown_repair_times():
    f = fails([10, 20]) + [FailureRecord(at=END + timedelta(days=3), fault_code="E-1", source="incident", ref="x",
                                         label="late"),
                           FailureRecord(at=T0 + timedelta(days=50), repair_minutes=None, source="work_order",
                                         ref="w", label="no repair time")]
    st = reliability_stats(f, T0, END)
    assert st.failures == 3 and st.mttr_minutes == pytest.approx(30)   # unknown repair time not averaged as 0


def test_stats_reject_a_backwards_window():
    with pytest.raises(ReliabilityInputError):
        reliability_stats([], END, T0)


# ---- Weibull-lite -----------------------------------------------------------------------------

def test_weibull_needs_the_minimum_sample():
    fit = weibull_fit([20.0, 30.0, 40.0])
    assert fit.status == "not_enough_data" and fit.beta is None and fit.eta_days is None
    assert str(MIN_INTERVALS_FOR_SHAPE) in fit.message


def test_weibull_wear_out_shape_from_tight_intervals():
    fit = weibull_fit([28, 30, 31, 32, 29, 30, 33, 27])
    assert fit.status == "ok" and fit.n == 8
    assert fit.beta > 5 and fit.pattern == "wear_out"
    assert 28 < fit.eta_days < 34 and 0.8 < fit.r_squared <= 1.0


def test_weibull_random_shape_from_exponential_like_intervals():
    # quantiles of an exponential distribution with mean 30 days: beta close to 1
    n = 9
    xs = [-30 * math.log(1 - (i - 0.3) / (n + 0.4)) for i in range(1, n + 1)]
    fit = weibull_fit(xs)
    assert fit.status == "ok" and fit.pattern == "random" and 0.8 <= fit.beta <= 1.3


def test_weibull_early_life_shape():
    n = 8
    xs = [10 * (-math.log(1 - (i - 0.3) / (n + 0.4))) ** (1 / 0.5) for i in range(1, n + 1)]
    fit = weibull_fit(xs)
    assert fit.pattern == "early_life" and fit.beta == pytest.approx(0.5, abs=0.05)


def test_weibull_rejects_zero_intervals():
    fit = weibull_fit([0.0, 10, 20, 30, 40, 50])
    assert fit.status == "invalid"


# ---- recommendations --------------------------------------------------------------------------

def test_not_enough_failures_keeps_the_task_and_says_so():
    rec = recommend_for_task(task(), fails([30, 30]), window_start=T0, window_end=END)
    assert rec.action == "keep" and rec.data_status == "not_enough_data"
    assert rec.proposed_interval_days is None and rec.rule_id == "PM-R1"
    assert "not enough data" in rec.reasons[0].lower()
    assert rec.policy_version == POLICY_VERSION and rec.source == SOURCE


def test_wear_out_failing_before_the_pm_shortens_it():
    rec = recommend_for_task(task(interval_days=60), fails([30, 31, 29, 32, 30, 28, 31]), window_start=T0,
                             window_end=END)
    assert rec.action == "shorten" and rec.data_status == "ok" and rec.rule_id == "PM-R3"
    assert 15 <= rec.proposed_interval_days < 30
    kinds = {e.kind for e in rec.evidence}
    assert {"failure_interval", "weibull", "mtbf"} <= kinds
    assert any("reliability" in a.lower() for a in rec.assumptions)
    assert any("calendar" in a.lower() for a in rec.assumptions)


def test_wear_out_well_past_the_pm_extends_it_capped_at_double():
    rec = recommend_for_task(task(interval_days=10), fails([30, 31, 29, 32, 30, 28, 31]), window_start=T0,
                             window_end=END)
    assert rec.action == "extend" and rec.proposed_interval_days == 20       # capped at 2x per step


def test_wear_out_close_to_the_pm_keeps_it():
    rec = recommend_for_task(task(interval_days=24), fails([30, 31, 29, 32, 30, 28, 31]), window_start=T0,
                             window_end=END)
    assert rec.action == "keep" and rec.data_status == "ok"


def test_drift_blocks_an_extension():
    rec = recommend_for_task(task(interval_days=10), fails([30, 31, 29, 32, 30, 28, 31]), window_start=T0,
                             window_end=END, drift_events=3)
    assert rec.action == "keep" and rec.rule_id == "PM-R5"
    assert any(e.kind == "drift" for e in rec.evidence)


def test_random_failures_remove_a_time_based_replacement():
    n = 9
    gaps = [-30 * math.log(1 - (i - 0.3) / (n + 0.4)) for i in range(1, n + 1)]
    rec = recommend_for_task(task(kind="replacement"), fails(gaps), window_start=T0, window_end=END + timedelta(days=200))
    assert rec.action == "remove" and rec.rule_id == "PM-R4"
    assert "condition" in " ".join(rec.reasons).lower()


def test_random_failures_keep_an_inspection():
    n = 9
    gaps = [-30 * math.log(1 - (i - 0.3) / (n + 0.4)) for i in range(1, n + 1)]
    rec = recommend_for_task(task(kind="inspection"), fails(gaps), window_start=T0, window_end=END + timedelta(days=200))
    assert rec.action == "keep"


def test_task_without_interval_cannot_be_tuned():
    rec = recommend_for_task(task(interval_days=None), fails([30, 31, 29, 32, 30, 28, 31]), window_start=T0,
                             window_end=END)
    assert rec.action == "keep" and rec.rule_id == "PM-R0"


def test_coverage_by_fault_code_or_machine_level():
    f = FailureRecord(at=T0, fault_code="e-1", source="incident", ref="x", label="x")
    assert task_covers(task(fault_codes=["E-1"]), f)
    assert not task_covers(task(fault_codes=["E-2"]), f)
    assert task_covers(task(fault_codes=[]), f)                           # machine-level task covers all


def test_machine_adds_a_task_for_an_uncovered_failure_mode():
    f = fails([30, 31, 29, 32, 30, 28, 31], code="E-9")
    recs = recommend_for_machine([task(fault_codes=["E-1"])], f, window_start=T0, window_end=END)
    assert [r.action for r in recs] == ["keep", "add"]
    add = recs[1]
    assert add.task_id is None and add.fault_code == "E-9" and add.rule_id == "PM-R6"
    assert add.proposed_interval_days is not None and add.proposed_interval_days < 30


def test_machine_add_needs_enough_failures():
    f = fails([30] * (MIN_FAILURES_FOR_ADD - 1), code="E-9")
    recs = recommend_for_machine([], f, window_start=T0, window_end=END)
    assert recs == []


def test_add_without_shape_leaves_the_interval_to_the_manual():
    f = fails([30, 40, 35], code="E-9")
    (add,) = recommend_for_machine([], f, window_start=T0, window_end=END)
    assert add.action == "add" and add.proposed_interval_days is None and add.data_status == "not_enough_data"


def test_target_reliability_is_validated():
    with pytest.raises(ReliabilityInputError):
        recommend_for_task(task(), [], window_start=T0, window_end=END, target_reliability=1.0)


def test_infer_interval_from_preventive_work_orders():
    ds = [T0 + timedelta(days=d) for d in (0, 29, 61, 90, 121)]
    assert infer_interval_days(ds) == 30
    assert infer_interval_days(ds[:2]) is None                           # too few to infer
