"""Brief 161: the plant's own KPI next to Racklore's, per shift, with the inputs, formulas and misses."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from rules.kpi import Period, Stop
from rules.kpi_check import (
    COVERAGE_WARNING, TOLERANCE_POINTS, CheckPeriod, PlantKpis, coverage_warning, independence, kpi_check,
)

UTC = timezone.utc
LINE = "line-1"


def at(day: int, h: int, m: int = 0) -> datetime:
    return datetime(2025, 10, day, h, m, tzinfo=UTC)


def period(day: int, hours: float, good: int = 900, scrap: int = 0, cycle: float = 20.0) -> Period:
    start = at(day, 7)
    return Period(line_id=LINE, machine_id=None, shift=None, start=start, end=start + timedelta(hours=hours),
                  good=good, scrap=scrap, ideal_cycle_seconds=cycle, ref=f"counts.csv row {day}")


def stop(day: int, h: int, m: int, minutes: float, planned: bool = False) -> Stop:
    s = at(day, h, m)
    return Stop(line_id=LINE, machine_id=None, start=s, end=s + timedelta(minutes=minutes), planned=planned,
                reason_code="JAM", reason_text=None, ref="stops.csv")


def test_one_row_per_period_and_kpi_with_plant_and_racklore_values():
    # 8 h shift, 48 min unplanned -> availability 90%; 900 parts x 20 s = 300 min over 432 run min.
    p = CheckPeriod(period=period(1, 8), label="2025-10-01",
                    plant=PlantKpis(availability=0.905, performance=0.70, quality=1.0, oee=0.60))
    out = kpi_check([p], [stop(1, 9, 0, 48)])
    assert [r.kpi for r in out.rows] == ["availability", "performance", "quality", "oee"]
    a = out.rows[0]
    assert a.racklore == pytest.approx(0.9) and a.plant == 0.905
    assert a.difference_points == pytest.approx(-0.5) and a.within_tolerance is True
    perf = out.rows[1]
    assert perf.racklore == pytest.approx(300 / 432)
    oee = out.rows[3]
    assert oee.racklore == pytest.approx(0.9 * 300 / 432)
    assert oee.difference_points == pytest.approx((0.9 * 300 / 432 - 0.60) * 100)
    assert oee.within_tolerance is False                       # 2.5 points apart
    [detail] = out.periods
    assert detail.stops_logged == 1 and detail.coverage_warning is None
    assert detail.inputs.unplanned_downtime_minutes == 48
    assert detail.formula["availability"].startswith("Availability = run time / planned production time = 432 / 480")


def test_summary_counts_shifts_within_two_points_per_kpi():
    ps = [CheckPeriod(period=period(d, 8), label=f"d{d}",
                      plant=PlantKpis(availability=a, performance=None, quality=1.0, oee=None))
          for d, a in ((1, 1.0), (2, 0.99), (3, 0.95))]
    out = kpi_check(ps, [])
    av = out.summary["availability"]
    assert (av.compared, av.within, av.share_within) == (3, 2, pytest.approx(2 / 3))
    assert out.summary["performance"].compared == 0 and out.summary["performance"].share_within is None
    assert out.summary["quality"].within == 3
    assert out.has_plant_values is True
    assert TOLERANCE_POINTS == 2.0


def test_exactly_two_points_counts_as_within():
    p = CheckPeriod(period=period(1, 8), label="x", plant=PlantKpis(availability=0.98))
    assert kpi_check([p], []).rows[0].within_tolerance is True


def test_no_plant_values_still_gives_racklore_values_and_formulas():
    out = kpi_check([CheckPeriod(period=period(1, 8), label="x", plant=PlantKpis())], [stop(1, 9, 0, 48)])
    assert out.has_plant_values is False
    assert out.rows[0].plant is None and out.rows[0].difference_points is None and out.rows[0].within_tolerance is None
    assert out.rows[0].racklore == pytest.approx(0.9)
    assert out.summary["oee"].compared == 0


def test_planned_stops_shorten_planned_time_and_each_period_gets_only_its_stops():
    ps = [CheckPeriod(period=period(1, 8), label="a", plant=PlantKpis()),
          CheckPeriod(period=period(2, 8), label="b", plant=PlantKpis())]
    out = kpi_check(ps, [stop(1, 7, 0, 60, planned=True), stop(2, 10, 0, 42)])
    a, b = out.periods
    assert (a.inputs.planned_downtime_minutes, a.inputs.unplanned_downtime_minutes, a.stops_logged) == (60, 0, 1)
    assert (b.inputs.planned_downtime_minutes, b.inputs.unplanned_downtime_minutes, b.stops_logged) == (0, 42, 1)


# ---- coverage warning ---------------------------------------------------------------------------------------

def test_coverage_warning_on_a_double_shift_whose_stops_cover_only_the_first_shift():
    # Normal shifts are 8 h; one day is 16.5 h planned but its stops run only 07:15 to 15:30.
    normal = [CheckPeriod(period=period(d, 8), label=f"d{d}", plant=PlantKpis()) for d in (1, 2, 3)]
    double = CheckPeriod(period=period(4, 16.5), label="d4", plant=PlantKpis(availability=0.41))
    stops = [stop(d, 9, 0, 30) for d in (1, 2, 3)] + [stop(4, 7, 15, 10), stop(4, 15, 20, 10)]
    out = kpi_check([*normal, double], stops)
    by = {p.label: p for p in out.periods}
    assert by["d4"].coverage_warning == COVERAGE_WARNING
    assert "stops may be missing for part of this period" in COVERAGE_WARNING
    assert all(by[f"d{d}"].coverage_warning is None for d in (1, 2, 3))
    assert out.summary["availability"].coverage_warnings == 1


def test_no_coverage_warning_on_a_long_day_whose_stops_span_most_of_it():
    assert coverage_warning(planned_production_minutes=990, normal_minutes=480, first_stop=at(1, 7),
                            last_stop_end=at(1, 19)) is None            # 12 h of 16.5 h = 73%
    assert coverage_warning(planned_production_minutes=700, normal_minutes=480, first_stop=at(1, 7),
                            last_stop_end=at(1, 9)) is None             # 1.46x: not a long day
    assert coverage_warning(planned_production_minutes=990, normal_minutes=480, first_stop=None,
                            last_stop_end=None) == COVERAGE_WARNING     # no stops at all on a long day


def test_independence_note_says_which_case_applies():
    derived = independence({"derived"})
    assert derived["availability"].startswith("Independent")
    assert "not independent" in derived["performance"]
    assert independence({"rated"})["performance"].startswith("Independent")
    assert "does not say" in independence(set())["performance"]
    assert "mixed" in independence({"rated", "derived"})["performance"]


def test_same_inputs_same_answer():
    ps = [CheckPeriod(period=period(d, 8), label=f"d{d}", plant=PlantKpis(oee=0.6)) for d in (2, 1)]
    stops = [stop(1, 9, 0, 30), stop(2, 9, 0, 30)]
    assert kpi_check(ps, stops) == kpi_check(list(reversed(ps)), list(reversed(stops)))
