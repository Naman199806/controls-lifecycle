"""Brief 217: meter maths (resets, rollover, gaps), due logic (whichever comes first) and the forecast."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from rules import usage_meters as um
from rules.data_quality import Sample

D = date(2026, 3, 10)
T0 = um.day_start(D)


def at(hours, value):
    return Sample(T0 + timedelta(hours=hours), value)


def test_run_hours_count_only_running_and_split_at_midnight():
    state = [at(-2, "running"), at(1, "stopped"), at(22, "running"), at(26, "stopped")]
    got = um.daily_run_hours(state, start=T0, end=T0 + timedelta(days=2))
    assert got == {D: 3.0, D + timedelta(days=1): 2.0}


def test_run_hours_do_not_count_across_a_gap():
    state = [at(0, 1), at(10, 0)]
    gap = [(T0 + timedelta(hours=2), T0 + timedelta(hours=6))]
    assert um.daily_run_hours(state, start=T0, end=T0 + timedelta(days=1), gaps=gap) == {D: 6.0}


def test_counts_handle_a_reset_and_a_rollover():
    samples = [at(1, 100), at(2, 160), at(3, 5), at(4, 25)]         # reset after 160: 5 are new
    assert um.daily_counts(samples, start=T0, end=T0 + timedelta(days=1)) == {D: 85.0}
    wrap = [at(1, 65_530), at(2, 4)]
    assert um.daily_counts(wrap, start=T0, end=T0 + timedelta(days=1)) == {D: 10.0}


def test_counts_across_a_gap_are_kept_on_the_day_they_show():
    samples = [at(-1, 10), at(30, 110)]
    assert um.daily_counts(samples, start=T0, end=T0 + timedelta(days=2)) == {D + timedelta(days=1): 100.0}


def test_manual_readings_spread_over_the_days_between():
    assert um.spread_manual(None, None, D, 500) == {D: 0.0}
    got = um.spread_manual(D - timedelta(days=4), 100.0, D, 140)
    assert len(got) == 4 and set(got.values()) == {10.0}
    with pytest.raises(ValueError):
        um.spread_manual(D - timedelta(days=1), 100.0, D, 90)
    assert um.spread_manual(D - timedelta(days=1), 100.0, D, 8, reset=True) == {D: 8}
    with pytest.raises(ValueError):
        um.spread_manual(D, 1.0, D, 2)


def test_rate_uses_the_last_14_complete_days_or_fewer_for_a_young_meter():
    usage = {D - timedelta(days=i): 10.0 for i in range(0, 30)}
    assert um.daily_rate(usage, today=D, first_day=D - timedelta(days=60)) == 10.0
    assert um.daily_rate({D - timedelta(days=1): 8.0}, today=D, first_day=D - timedelta(days=2)) == 4.0
    assert um.daily_rate({D: 8.0}, today=D, first_day=D) is None


def test_due_is_whichever_comes_first_and_warns_at_the_plant_percent():
    s = um.evaluate([um.Criterion("run_hours", 500, 455), um.Criterion("days", 90, 10)], warn_pct=90,
                    rates={"run_hours": 15.0})
    assert s.state == "warning" and s.days_left == 3 and s.text == "due in about 3 days at the current rate"
    assert um.evaluate([um.Criterion("run_hours", 500, 455)], warn_pct=95).state == "ok"
    due = um.evaluate([um.Criterion("cycles", 1000, 10), um.Criterion("days", 30, 30)])
    assert due.state == "due" and due.days_left == 0 and due.text == "due now"


def test_forecast_says_when_the_calendar_is_first_or_nothing_is_used():
    s = um.evaluate([um.Criterion("cycles", 1000, 0), um.Criterion("days", 30, 29)], rates={"cycles": 10})
    assert s.days_left == 1 and s.text == "due in about 1 day by the calendar"
    s = um.evaluate([um.Criterion("parts", 1000, 100)], rates={"parts": 0.0})
    assert s.days_left is None and "no forecast" in s.text


def test_a_plan_counts_from_its_last_service_and_flagged_meters_only_suggest():
    from types import SimpleNamespace as NS

    plan = NS(every_run_hours=100, every_cycles=None, every_parts=None, every_days=30, base_on=D - timedelta(days=5),
              base_run_hours=3.0, base_cycles=0.0, base_parts=0.0)
    usage = {"run_hours": {D - timedelta(days=9): 50.0, D - timedelta(days=5): 8.0, D: 100.0}}
    crit = um.plan_criteria(plan, usage, D)
    assert [(c.kind, c.used) for c in crit] == [("run_hours", 105.0), ("days", 5)]
    status = um.evaluate(crit)
    assert um.due_reason(status) == "105 run hours of 100"
    assert um.may_auto_create(status, []) and not um.may_auto_create(status, ["run_hours"])
