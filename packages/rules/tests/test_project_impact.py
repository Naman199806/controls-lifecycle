"""Project result check (brief 124): before/after KPI, same shift pattern, minimum production days, planned downtime
excluded, noise, payback. Hand-checked numbers, synthetic data only."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from rules.kpi import Period, Stop
from rules.project_impact import (
    IMPACT_SOURCE, MIN_PRODUCTION_DAYS, ImpactInputError, assess, headline, payback,
)

UTC = timezone.utc
CHANGE = date(2026, 11, 16)           # the project was marked done on this day (a Monday)
AS_OF = datetime(2026, 12, 14, tzinfo=UTC)


def day_period(d: date, good: int, *, shift="A", h0=6, h1=14, scrap=0, line="L1", ideal=3.0):
    start = datetime(d.year, d.month, d.day, h0, tzinfo=UTC)
    return Period(line_id=line, machine_id=None, shift=shift, start=start,
                  end=start + timedelta(hours=h1 - h0), good=good, scrap=scrap, ideal_cycle_seconds=ideal,
                  ref="mes-line3.csv row 1")


def weekdays(first: date, n: int) -> list[date]:
    out, d = [], first
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def series(first: date, n: int, good: int, wobble: int = 0, **kw) -> list[Period]:
    """n production days; good count alternates +-wobble so the days are not identical."""
    return [day_period(d, good + (wobble if i % 2 else -wobble), **kw) for i, d in enumerate(weekdays(first, n))]


# 480 min shift, ideal 3 s: 9600 parts = 100 %.  6720 good = 70.0 % OEE, 7030 good = 73.2 %.
BEFORE_START = date(2026, 10, 19)       # 4 weeks of weekdays up to Friday 13 Nov
AFTER_START = date(2026, 11, 16)


def test_improved_with_enough_data_and_a_window():
    periods = series(BEFORE_START, 20, 6720, 100) + series(AFTER_START, 20, 7030, 100)
    r = assess(periods, [], kpi="oee", change_on=CHANGE, as_of=AS_OF)
    assert r.label == "improved"
    assert r.before.value == pytest.approx(70.0, abs=0.01)
    assert r.after.value == pytest.approx(73.2, abs=0.05)
    assert r.delta_points == pytest.approx(3.2, abs=0.05)
    assert r.before.production_days == 20 and r.after.production_days == 20
    assert r.before.end <= CHANGE <= r.after.start
    assert r.confidence == "high"
    assert r.source == IMPACT_SOURCE and r.data_sources == ["mes-line3.csv"]
    assert headline(r) == "improved, +3.2 OEE points"
    assert "Before" in r.formula["before"] and "After" in r.formula["after"]


def test_not_enough_data_before_and_after():
    r = assess(series(BEFORE_START, MIN_PRODUCTION_DAYS - 1, 6720) + series(AFTER_START, 20, 7030), [],
               change_on=CHANGE, as_of=AS_OF)
    assert r.label == "not_enough_data" and r.delta_points is None and r.confidence == "none"
    assert "9 production days before" in r.reason and "10" in r.reason
    assert headline(r).startswith("not enough data")
    r = assess(series(BEFORE_START, 20, 6720) + series(AFTER_START, 4, 7030), [], change_on=CHANGE, as_of=AS_OF)
    assert r.label == "not_enough_data" and "4 production days after" in r.reason
    # exactly the minimum on both sides is enough
    r = assess(series(BEFORE_START, 10, 6000) + series(AFTER_START, 10, 8000), [], change_on=CHANGE, as_of=AS_OF)
    assert r.label == "improved"


def test_no_data_at_all():
    r = assess([], [], change_on=CHANGE, as_of=AS_OF)
    assert r.label == "not_enough_data" and "0 production days before" in r.reason


def test_noise_is_not_a_result():
    # +0.2 points on days that swing by +-6 points: no change, however many days
    periods = series(BEFORE_START, 20, 6720, 600) + series(AFTER_START, 20, 6740, 600)
    r = assess(periods, [], change_on=CHANGE, as_of=AS_OF)
    assert r.label == "no_change"
    assert abs(r.delta_points) < r.threshold_points
    assert headline(r).startswith("no change")


def test_worse():
    r = assess(series(BEFORE_START, 20, 7030, 50) + series(AFTER_START, 20, 6420, 50), [], change_on=CHANGE,
               as_of=AS_OF)
    assert r.label == "worse" and r.delta_points < -5
    assert headline(r).startswith("worse, -")


def test_planned_downtime_is_excluded_not_counted_as_a_loss():
    # After the change the line has 60 min planned changeover every day: availability must not drop.
    before = series(BEFORE_START, 20, 6720)
    # 420 production minutes left: same 70 % of the planned time = 6720 * 420/480 = 5880 good
    after = series(AFTER_START, 20, 5880)
    stops = [Stop(line_id="L1", machine_id=None, start=p.start + timedelta(hours=1), end=p.start + timedelta(hours=2),
                  planned=True, reason_code="CO", reason_text="Changeover", ref="mes-line3.csv row 9")
             for p in after]
    r = assess(before + after, stops, kpi="availability", change_on=CHANGE, as_of=AS_OF)
    assert r.label == "no_change"
    assert r.after.planned_downtime_minutes == pytest.approx(60 * 20)
    assert r.after.value == pytest.approx(100.0)
    # the same stops, unplanned, are a loss and show up as worse
    unplanned = [Stop(line_id=s.line_id, machine_id=None, start=s.start, end=s.end, planned=False,
                      reason_code="JAM", reason_text="Jam", ref=s.ref) for s in stops]
    r = assess(before + after, unplanned, kpi="availability", change_on=CHANGE, as_of=AS_OF)
    assert r.label == "worse"


def test_same_shift_pattern_only():
    # Before: shifts A and B. After: only shift A (B dropped). Compare shift A with shift A.
    before = series(BEFORE_START, 20, 6720) + series(BEFORE_START, 20, 3000, shift="B", h0=14, h1=22)
    after = series(AFTER_START, 20, 7030)
    r = assess(before + after, [], change_on=CHANGE, as_of=AS_OF)
    assert r.shifts == ["A"]
    assert r.before.value == pytest.approx(70.0, abs=0.01)       # shift B's poor 31 % does not drag "before" down
    assert any("shift B" in w for w in r.warnings)
    assert r.label == "improved"


def test_no_shift_in_common_is_not_enough_data():
    r = assess(series(BEFORE_START, 20, 6720, shift="A") + series(AFTER_START, 20, 7030, shift="C"), [],
               change_on=CHANGE, as_of=AS_OF)
    assert r.label == "not_enough_data" and "shift" in r.reason


def test_after_window_stops_at_as_of_and_other_lines_are_ignored():
    periods = series(BEFORE_START, 20, 6720) + series(AFTER_START, 20, 7030)
    periods += series(AFTER_START, 20, 1000, line="OTHER")
    r = assess(periods, [], change_on=CHANGE, as_of=datetime(2026, 11, 27, tzinfo=UTC), line_id="L1")
    assert r.after.production_days == 10 and r.label == "improved"


def test_target_reached_and_baseline():
    periods = series(BEFORE_START, 20, 6720) + series(AFTER_START, 20, 7030)
    r = assess(periods, [], change_on=CHANGE, as_of=AS_OF, target=73.0)
    assert r.target_reached is True
    r = assess(periods, [], change_on=CHANGE, as_of=AS_OF, target=80.0)
    assert r.target_reached is False
    assert assess(periods, [], change_on=CHANGE, as_of=AS_OF).target_reached is None


def test_deterministic_and_input_checks():
    periods = series(BEFORE_START, 20, 6720, 80) + series(AFTER_START, 20, 7030, 80)
    a = assess(periods, [], change_on=CHANGE, as_of=AS_OF)
    b = assess(list(reversed(periods)), [], change_on=CHANGE, as_of=AS_OF)
    assert a == b
    with pytest.raises(ImpactInputError):
        assess(periods, [], kpi="mtbf", change_on=CHANGE, as_of=AS_OF)
    with pytest.raises(ImpactInputError):
        assess(periods, [], change_on=CHANGE, as_of=AS_OF, window_days=3)
    with pytest.raises(ImpactInputError):
        assess(periods, [], change_on=CHANGE, as_of=datetime(2026, 11, 1, tzinfo=UTC))


# ---- payback ------------------------------------------------------------------------------------------

def _improved():
    return assess(series(BEFORE_START, 20, 6720) + series(AFTER_START, 20, 7200), [], change_on=CHANGE, as_of=AS_OF)


def test_payback_from_the_measured_change():
    r = _improved()                                           # +5.0 points of 480 planned min = 24 min per day
    assert r.delta_points == pytest.approx(5.0, abs=0.01)
    p = payback(r, actual_cost=20_000, downtime_cost_per_hour=600)
    assert p.status == "ok"
    assert p.minutes_gained_per_day == pytest.approx(24.0, abs=0.1)
    assert p.value_per_day == pytest.approx(240.0, abs=1)     # 24 min = 0.4 h x 600
    # 20 production days in 28 calendar days -> ~260 production days a year
    assert 55_000 < p.value_per_year < 70_000
    assert p.payback_months == pytest.approx(20_000 / p.value_per_year * 12, abs=0.01)
    assert "600" in p.formula and "20,000" in p.formula


def test_payback_states():
    r = _improved()
    assert payback(r, actual_cost=None, downtime_cost_per_hour=600).status == "needs_cost"
    assert payback(r, actual_cost=1000, downtime_cost_per_hour=None).status == "needs_downtime_cost"
    flat = assess(series(BEFORE_START, 20, 6720) + series(AFTER_START, 20, 6720), [], change_on=CHANGE, as_of=AS_OF)
    assert payback(flat, actual_cost=1000, downtime_cost_per_hour=600).status == "no_gain"
    few = assess(series(BEFORE_START, 3, 6720), [], change_on=CHANGE, as_of=AS_OF)
    assert payback(few, actual_cost=1000, downtime_cost_per_hour=600).status == "needs_result"
    with pytest.raises(ImpactInputError):
        payback(r, actual_cost=-1, downtime_cost_per_hour=600)
