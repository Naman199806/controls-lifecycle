"""rules.payback: deterministic cost and payback for an improvement proposal (brief 78)."""
from __future__ import annotations

import pytest

from rules.payback import (
    CALCULATOR_VERSION, DEFAULT_REDUCTION, PAYBACK_SOURCE, PaybackInputError, PaybackInputs, Range, ValuePerMinute,
    calculate, default_inputs, weekly_minutes,
)


def flat(rate):
    return ValuePerMinute(method="flat", rate_per_minute=rate)


def base(**kw):
    d = dict(parts_cost=Range(low=2000, high=2000), labour_hours=Range(low=8, high=8), labour_rate_per_hour=60,
             install_downtime_minutes=Range(low=60, high=60), loss_minutes_per_week=120,
             expected_reduction=Range(low=0.5, high=0.5), value=flat(10))
    d.update(kw)
    return PaybackInputs(**d)


def test_point_estimate_numbers_and_formula():
    r = calculate(base())
    # one-time: parts 2000 + labour 8 h x 60 = 480 + install downtime 60 min x 10 = 600
    assert r.one_time_cost == Range(low=3080, high=3080)
    assert r.recovered_minutes_per_week == Range(low=60, high=60)
    assert r.value_per_minute == 10
    assert r.weekly_benefit == Range(low=600, high=600)
    assert r.annual_benefit == Range(low=30000, high=30000)          # 50 weeks
    assert r.payback_months == Range(low=1.2, high=1.2)              # 3080 / 30000 x 12 = 1.232
    assert r.net_3yr == Range(low=86920, high=86920)                 # 3 x 30000 - 3080
    assert not r.is_estimate
    assert r.calculator_version == CALCULATOR_VERSION and r.source == PAYBACK_SOURCE
    assert "3080" in r.formula["one_time_cost"] and "2000" in r.formula["one_time_cost"]
    assert "60 min/week" in r.formula["recovered_minutes_per_week"]
    assert set(r.formula) >= {"one_time_cost", "recovered_minutes_per_week", "value_per_minute", "weekly_benefit",
                              "annual_benefit", "payback_months", "net_3yr"}
    assert r.inputs == base()                                       # every input echoed back


def test_ranges_pair_worst_and_best_case():
    r = calculate(base(parts_cost=Range(low=1000, high=3000), expected_reduction=Range(low=0.25, high=0.75)))
    assert r.is_estimate
    assert r.one_time_cost == Range(low=2080, high=4080)
    assert r.recovered_minutes_per_week == Range(low=30, high=90)
    # best case payback: lowest cost / highest benefit; worst: highest cost / lowest benefit
    assert r.payback_months.low == pytest.approx(round(2080 / 45000 * 12, 1))
    assert r.payback_months.high == pytest.approx(round(4080 / 15000 * 12, 1))
    assert r.net_3yr == Range(low=3 * 15000 - 4080, high=3 * 45000 - 2080)


def test_margin_value_per_minute_and_labour_freed_and_recurring():
    v = ValuePerMinute(method="margin", margin_per_unit=0.4, units_per_minute=20)
    r = calculate(base(value=v, labour_hours_freed_per_week=Range(low=2, high=2),
                       recurring_cost_per_year=Range(low=1000, high=1000)))
    assert r.value_per_minute == 8
    assert "0.4 x 20" in r.formula["value_per_minute"]
    assert r.weekly_benefit == Range(low=60 * 8 + 2 * 60, high=600)
    assert r.annual_benefit == Range(low=600 * 50 - 1000, high=29000)
    assert r.labour_hours_freed_per_year == Range(low=100, high=100)


def test_never_pays_back_when_benefit_is_not_positive():
    r = calculate(base(expected_reduction=Range(low=0, high=0.5), recurring_cost_per_year=Range(low=500, high=500)))
    assert r.payback_months.low is not None and r.payback_months.high is None
    assert any("does not pay back" in w for w in r.warnings)
    r = calculate(base(loss_minutes_per_week=0))
    assert r.payback_months == Range(low=None, high=None)


def test_missing_cost_or_value_gives_no_payback_with_a_warning():
    r = calculate(base(parts_cost=None))
    assert r.one_time_cost is None and r.payback_months is None and r.net_3yr is None
    assert any("parts cost" in w for w in r.warnings)
    r = calculate(base(value=None))
    assert r.value_per_minute is None and r.weekly_benefit is None and r.payback_months is None
    assert any("value per minute" in w for w in r.warnings)


def test_zero_cost_pays_back_immediately():
    r = calculate(base(parts_cost=Range(low=0, high=0), labour_hours=Range(low=0, high=0),
                       install_downtime_minutes=Range(low=0, high=0)))
    assert r.payback_months == Range(low=0, high=0)


@pytest.mark.parametrize("kw", [
    {"parts_cost": Range(low=-1, high=5)},
    {"labour_rate_per_hour": -5},
    {"expected_reduction": Range(low=0.2, high=1.5)},
    {"loss_minutes_per_week": -3},
    {"weeks_per_year": 0},
    {"weeks_per_year": 60},
    {"horizon_years": 0},
])
def test_bad_inputs_raise_a_coded_error(kw):
    with pytest.raises(PaybackInputError) as e:
        calculate(base(**kw))
    assert e.value.field and str(e.value)


def test_range_order_and_value_method_are_checked():
    with pytest.raises(PaybackInputError):
        Range(low=5, high=1).check("parts cost")
    with pytest.raises(PaybackInputError):
        calculate(base(value=ValuePerMinute(method="margin", margin_per_unit=1)))
    with pytest.raises(PaybackInputError):
        calculate(base(value=ValuePerMinute(method="flat")))


def test_deterministic_and_json_round_trip():
    i = base(parts_cost=Range(low=1000, high=3000))
    a, b = calculate(i), calculate(PaybackInputs.model_validate_json(i.model_dump_json()))
    assert a == b
    assert a.model_dump(mode="json")["payback_months"]["low"] == a.payback_months.low


def test_weekly_minutes_from_a_kpi_window():
    assert weekly_minutes(300, 14) == 150
    assert weekly_minutes(100, 7) == 100
    assert weekly_minutes(10, 3) == pytest.approx(23.333, abs=1e-3)
    with pytest.raises(PaybackInputError):
        weekly_minutes(10, 0)


def test_default_inputs_by_category():
    d = default_inputs("poka_yoke", loss_minutes_per_week=200, value=flat(5))
    assert d.expected_reduction == DEFAULT_REDUCTION["poka_yoke"]
    assert d.parts_cost is None and d.loss_minutes_per_week == 200
    d = default_inputs("automation", loss_minutes_per_week=200, value=None,
                       labour_hours=Range(low=40, high=80), install_downtime_minutes=Range(low=240, high=480))
    assert d.labour_hours == Range(low=40, high=80)
    assert set(DEFAULT_REDUCTION) == {"fix", "spare", "pm_change", "poka_yoke", "retrofit", "automation", "redesign"}
    assert all(0 < r.low <= r.high <= 1 for r in DEFAULT_REDUCTION.values())
    with pytest.raises(PaybackInputError):
        default_inputs("magic", loss_minutes_per_week=1, value=None)
