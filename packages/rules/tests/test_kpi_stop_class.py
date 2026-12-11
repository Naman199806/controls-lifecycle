"""Brief 163: the third stop class (planned, but an OEE loss) and the coverage warning on every OEE result.

Hand-checked numbers on one 480-minute shift: 30 min "Planned - Not included in OEE" (break), 20 min "Planned -
Included in OEE" (cleaning), 45 min unplanned.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from rules.kpi import Period, Stop, line_report, oee, oee_by, pareto, reliability
from rules.kpi_check import COVERAGE_WARNING

UTC = timezone.utc


def t(day, h, m=0):
    return datetime(2026, 11, day, h, m, tzinfo=UTC)


def shift(day, h0, h1, good=7000, scrap=300, label="A"):
    return Period(line_id="L1", machine_id=None, shift=label, start=t(day, h0), end=t(day, h1), good=good,
                  scrap=scrap, ideal_cycle_seconds=3.0, ref=f"row {day}")


def stop(day, h0, m0, h1, m1, planned=False, oee_loss=None, code="JAM"):
    kw = {} if oee_loss is None else {"oee_loss": oee_loss}
    return Stop(line_id="L1", machine_id="M1", start=t(day, h0, m0), end=t(day, h1, m1), planned=planned,
                reason_code=code, reason_text=None, ref="row x", **kw)


BREAK = dict(planned=True, oee_loss=False, code="BREAK")          # Planned - Not included in OEE
CLEANING = dict(planned=True, oee_loss=True, code="CLEANING")     # Planned - Included in OEE


def test_oee_loss_defaults_to_not_planned():
    assert stop(2, 9, 0, 9, 30, planned=True).oee_loss is False
    assert stop(2, 9, 0, 9, 30).oee_loss is True
    assert stop(2, 9, 0, 9, 30, **CLEANING).oee_loss is True


def test_three_stop_classes_in_availability():
    p = shift(2, 6, 14)
    stops = [stop(2, 7, 0, 7, 30, **BREAK), stop(2, 9, 0, 9, 20, **CLEANING), stop(2, 10, 0, 10, 45)]
    r = oee([p], stops)
    i = r.inputs
    assert (i.period_minutes, i.planned_downtime_minutes, i.planned_production_minutes) == (480, 30, 450)
    assert (i.unplanned_downtime_minutes, i.planned_loss_minutes, i.run_minutes) == (45, 20, 385)
    assert r.availability == pytest.approx(385 / 450)
    assert "20" in r.formula["run_time"] and "planned stops counted in OEE" in r.formula["run_time"]


def test_without_the_new_class_nothing_moves():
    p = shift(2, 6, 14)
    stops = [stop(2, 7, 0, 7, 30, planned=True), stop(2, 10, 0, 10, 45)]
    i = oee([p], stops).inputs
    assert (i.planned_downtime_minutes, i.unplanned_downtime_minutes, i.planned_loss_minutes, i.run_minutes) == \
        (30, 45, 0, 405)


def test_excluded_time_wins_over_loss_time_in_the_same_minutes():
    p = shift(2, 6, 14)
    stops = [stop(2, 9, 0, 10, 0, **BREAK), stop(2, 9, 30, 10, 30, **CLEANING), stop(2, 9, 45, 10, 15)]
    i = oee([p], stops).inputs
    assert i.planned_downtime_minutes == 60
    # 10:00-10:30 is a loss; 10:00-10:15 of it is also unplanned.
    assert (i.unplanned_downtime_minutes, i.planned_loss_minutes, i.run_minutes) == (15, 15, 390)


def test_unplanned_measures_keep_using_planned():
    stops = [stop(2, 9, 0, 9, 20, **CLEANING), stop(2, 10, 0, 10, 45)]
    rows = pareto(stops, "reason")
    assert [r.key for r in rows] == ["JAM"]
    rel = reliability(stops, basis_minutes=480)
    assert (rel[0].failures, rel[0].downtime_minutes, rel[0].planned_minutes) == (1, 45, 20)
    rep = line_report([shift(2, 6, 14)], stops, start=t(2, 0), end=t(3, 0))
    assert rep.planned_downtime_minutes == 20
    assert [r.key for r in rep.top_losses] == ["M1|JAM"]


# ---- coverage warning ---------------------------------------------------------------------------------------

def _days(n_normal: int):
    return [shift(d, 7, 15) for d in range(2, 2 + n_normal)]


def test_coverage_warning_shows_on_the_oee_result():
    # Four normal 8 h shifts and one 16.5 h double shift whose stops cover only its first hours.
    double = Period(line_id="L1", machine_id=None, shift="A", start=t(9, 7), end=t(9, 7) + timedelta(hours=16.5),
                    good=7000, scrap=0, ideal_cycle_seconds=3.0, ref="row 9")
    stops = [stop(9, 7, 15, 7, 45), stop(9, 11, 0, 11, 30)]
    r = oee(_days(4) + [double], stops)
    assert COVERAGE_WARNING in r.warnings
    days = {o.key: o for o in oee_by(_days(4) + [double], stops, "day")}
    assert COVERAGE_WARNING in days["2026-11-09"].warnings
    assert COVERAGE_WARNING not in days["2026-11-02"].warnings


def test_no_coverage_warning_when_the_stops_span_the_long_period():
    double = Period(line_id="L1", machine_id=None, shift="A", start=t(9, 7), end=t(9, 7) + timedelta(hours=16.5),
                    good=7000, scrap=0, ideal_cycle_seconds=3.0, ref="row 9")
    stops = [stop(9, 7, 15, 7, 45), stop(9, 22, 0, 22, 30)]
    assert COVERAGE_WARNING not in oee(_days(4) + [double], stops).warnings


def test_no_coverage_warning_on_normal_periods():
    assert COVERAGE_WARNING not in oee(_days(5), [stop(2, 7, 15, 7, 45)]).warnings
    assert COVERAGE_WARNING not in oee([], []).warnings
