"""Deterministic OEE, Pareto, MTBF/MTTR and period comparison (brief 75). Hand-checked numbers."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from rules.kpi import (
    KPI_SOURCE, Period, Stop, compare, line_report, oee, oee_by, pareto, reliability,
)

UTC = timezone.utc


def t(day, h, m=0):
    return datetime(2026, 11, day, h, m, tzinfo=UTC)


def shift(day, h0, h1, good, scrap, ideal=3.0, line="L1", machine=None, label="A"):
    end = t(day, h1) if h1 > h0 else t(day, 0) + timedelta(days=1, hours=h1)
    return Period(line_id=line, machine_id=machine, shift=label, start=t(day, h0), end=end, good=good,
                  scrap=scrap, ideal_cycle_seconds=ideal, ref=f"row {day}{label}")


def stop(day, h0, m0, h1, m1, planned=False, machine="M1", line="L1", code="JAM", text="Jam"):
    return Stop(line_id=line, machine_id=machine, start=t(day, h0, m0), end=t(day, h1, m1), planned=planned,
                reason_code=code, reason_text=text, ref="row x")


def test_textbook_oee():
    # 480 min shift, 30 min planned (excluded), 45 min unplanned; 3 s ideal cycle; 7000 good + 300 scrap.
    p = shift(2, 6, 14, 7000, 300)
    stops = [stop(2, 9, 0, 9, 30, planned=True, code="CIP"), stop(2, 10, 0, 10, 45)]
    r = oee([p], stops)
    i = r.inputs
    assert (i.period_minutes, i.planned_downtime_minutes, i.planned_production_minutes) == (480, 30, 450)
    assert (i.unplanned_downtime_minutes, i.run_minutes) == (45, 405)
    assert (i.total_count, i.good_count, i.scrap_count) == (7300, 7000, 300)
    assert i.ideal_output_minutes == pytest.approx(365.0)
    assert r.availability == pytest.approx(405 / 450)
    assert r.performance == pytest.approx(365 / 405)
    assert r.quality == pytest.approx(7000 / 7300)
    assert r.oee == pytest.approx(r.availability * r.performance * r.quality)
    assert r.oee == pytest.approx(7000 * 3 / 60 / 450)   # = good units at ideal speed / planned production time
    assert "405" in r.formula["availability"] and "450" in r.formula["availability"]
    assert r.source == KPI_SOURCE and "ISO 22400" in KPI_SOURCE
    assert not r.warnings


def test_planned_downtime_is_excluded_not_counted_as_loss():
    p = shift(2, 6, 14, 9600, 0)                     # 9600 * 3 s = 480 min ideal
    r_planned = oee([p], [stop(2, 6, 0, 8, 0, planned=True)])
    assert r_planned.availability == 1.0
    r_unplanned = oee([p], [stop(2, 6, 0, 8, 0, planned=False)])
    assert r_unplanned.availability == pytest.approx(360 / 480)


def test_overlapping_stops_union_and_planned_wins():
    p = shift(2, 6, 14, 100, 0)
    stops = [stop(2, 7, 0, 8, 0, machine="M1"), stop(2, 7, 30, 8, 30, machine="M2"),   # union 90 min
             stop(2, 8, 15, 9, 0, planned=True, machine="M3")]                           # planned 45, overlaps 15
    i = oee([p], stops).inputs
    assert i.planned_downtime_minutes == 45
    assert i.unplanned_downtime_minutes == 75   # 07:00-08:15
    assert i.run_minutes == 480 - 45 - 75


def test_stops_are_clipped_to_the_period_and_other_lines_ignored():
    p = shift(2, 6, 14, 100, 0)
    stops = [stop(2, 5, 0, 6, 30), stop(2, 13, 50, 15, 0), stop(2, 7, 0, 8, 0, line="L2", machine="X")]
    assert oee([p], stops).inputs.unplanned_downtime_minutes == 40


def test_machine_level_period_only_takes_its_own_stops():
    p = shift(2, 6, 14, 100, 0, machine="M1")
    stops = [stop(2, 7, 0, 7, 10, machine="M1"), stop(2, 8, 0, 9, 0, machine="M2"),
             stop(2, 10, 0, 10, 5, machine=None)]   # a line-wide stop hits every machine
    assert oee([p], stops).inputs.unplanned_downtime_minutes == 15


def test_empty_and_degenerate_inputs_give_none_not_errors():
    r = oee([], [])
    assert r.availability is None and r.oee is None
    p = shift(2, 6, 14, 0, 0)
    r = oee([p], [stop(2, 6, 0, 14, 0)])
    assert r.availability == 0 and r.performance is None and r.quality is None and r.oee is None
    assert any("no run time" in w for w in r.warnings)


def test_performance_above_100_percent_is_flagged_not_capped():
    r = oee([shift(2, 6, 14, 20000, 0)], [])
    assert r.performance == pytest.approx(1000 / 480)
    assert any("ideal cycle time" in w for w in r.warnings)


def test_oee_by_shift_day_line_machine_weights_by_time():
    ps = [shift(2, 6, 14, 9000, 0, label="A"), shift(2, 14, 22, 4800, 0, label="B"),
          shift(3, 6, 14, 9600, 0, label="A")]
    by_shift = {g.key: g for g in oee_by(ps, [], "shift")}
    assert set(by_shift) == {"A", "B"}
    assert by_shift["A"].inputs.planned_production_minutes == 960
    assert by_shift["A"].oee == pytest.approx((9000 + 9600) * 3 / 60 / 960)
    by_day = [g.key for g in oee_by(ps, [], "day")]
    assert by_day == ["2026-11-02", "2026-11-03"]
    whole = oee(ps, [])
    assert whole.oee == pytest.approx((9000 + 4800 + 9600) * 3 / 60 / 1440)   # not the mean of the shifts
    by_line = oee_by(ps + [shift(2, 6, 14, 100, 0, line="L2")], [], "line")
    assert [g.key for g in by_line] == ["L1", "L2"]
    by_machine = oee_by([shift(2, 6, 14, 100, 0, machine="M1"), shift(2, 6, 14, 100, 0)], [], "machine")
    assert [g.key for g in by_machine] == ["M1"]
    with pytest.raises(ValueError):
        oee_by(ps, [], "week")


def test_pareto_by_reason_and_machine_unplanned_only():
    stops = [stop(2, 6, 0, 6, 30, code="JAM"), stop(2, 7, 0, 7, 10, code="JAM", machine="M2"),
             stop(2, 8, 0, 8, 20, code="EST", text="E-stop"), stop(2, 9, 0, 11, 0, planned=True, code="CIP")]
    rows = pareto(stops, "reason")
    assert [(r.key, r.minutes, r.events) for r in rows] == [("JAM", 40, 2), ("EST", 20, 1)]
    assert rows[0].share == pytest.approx(40 / 60) and rows[-1].cumulative_share == pytest.approx(1.0)
    assert rows[0].label == "JAM · Jam"
    by_m = pareto(stops, "machine")
    assert [(r.key, r.minutes) for r in by_m] == [("M1", 50), ("M2", 10)]
    pair = pareto(stops, "machine_reason")
    assert (pair[0].machine_id, pair[0].reason_code, pair[0].minutes) == ("M1", "JAM", 30)
    clipped = pareto(stops, "reason", start=t(2, 6, 15), end=t(2, 7, 5))
    assert [(r.key, r.minutes) for r in clipped] == [("JAM", 20)]
    no_code = pareto([stop(2, 6, 0, 6, 5, code=None, text="Waiting for operator")], "reason")
    assert no_code[0].key == "Waiting for operator"
    assert pareto([stop(2, 6, 0, 6, 5, code=None, text=None)], "reason")[0].label == "No reason given"


def test_mtbf_mttr_per_machine():
    stops = [stop(2, 6, 0, 6, 30), stop(2, 10, 0, 10, 10), stop(2, 12, 0, 13, 0, planned=True),
             stop(2, 7, 0, 7, 20, machine="M2")]
    rel = {r.machine_id: r for r in reliability(stops, basis_minutes=480)}
    m1 = rel["M1"]
    assert (m1.failures, m1.downtime_minutes) == (2, 40)
    assert m1.mttr_minutes == pytest.approx(20)
    assert m1.mtbf_minutes == pytest.approx((480 - 60 - 40) / 2)     # planned stop time is not operating time
    assert rel["M2"].mtbf_minutes == pytest.approx(460)
    assert list(rel) == ["M1", "M2"]  # most downtime first
    none = reliability([stop(2, 12, 0, 13, 0, planned=True)], basis_minutes=480)
    assert none[0].failures == 0 and none[0].mtbf_minutes is None and none[0].mttr_minutes is None


def test_compare_points_change():
    a = oee([shift(2, 6, 14, 8000, 0)], [])
    b = oee([shift(1, 6, 14, 9600, 0)], [])
    d = compare(a, b)
    assert d.oee_points == pytest.approx((a.oee - b.oee) * 100)
    assert d.direction == "down"
    assert compare(a, oee([], [])).oee_points is None


def test_line_report_window_previous_period_trend_and_top_losses():
    periods = [shift(d, 6, 14, 8000 + d * 10, 100) for d in range(1, 15)]
    stops = [stop(d, 7, 0, 7, 20 + d) for d in range(1, 15)] + [stop(10, 9, 0, 9, 45, machine="M2", code="EST")]
    rep = line_report(periods, stops, start=t(8, 0), end=t(15, 0), line_id="L1")
    assert rep.window.days == 7 and rep.previous_window.end == t(8, 0)
    assert [p.key for p in rep.trend] == [f"2026-11-{d:02d}" for d in range(8, 15)]
    assert rep.current.inputs.period_minutes == 7 * 480 and rep.previous.inputs.period_minutes == 7 * 480
    assert rep.change.oee_points is not None
    assert rep.top_losses[0].machine_id == "M1" and rep.top_losses[0].reason_code == "JAM"
    assert {r.key for r in rep.pareto_machine} == {"M1", "M2"}
    assert rep.reliability[0].machine_id == "M1"
    assert len(rep.by_shift) == 1
    with pytest.raises(ValueError):
        line_report(periods, stops, start=t(8, 0), end=t(8, 0), line_id="L1")


def test_same_inputs_same_answer_whatever_the_order():
    ps = [shift(2, 6, 14, 9000, 10), shift(2, 14, 22, 8000, 20, label="B")]
    ss = [stop(2, 7, 0, 7, 30), stop(2, 15, 0, 15, 5, machine="M2"), stop(2, 7, 10, 7, 40, machine="M3")]
    assert oee(ps, ss) == oee(list(reversed(ps)), list(reversed(ss)))
    assert pareto(ss, "reason") == pareto(list(reversed(ss)), "reason")


def test_line_report_scans_the_stop_log_once_for_all_periods(monkeypatch):
    """Brief 167: the week view's stops are scanned once for every period together (current and previous, then
    every grouping reuses it), not once per call, and the answer is the same."""
    import rules.kpi as kpi

    periods = [shift(d, h0, h1, 1000 + d, 20 + d, label=lab, machine=m)
               for d in range(2, 12) for (h0, h1, lab) in ((6, 14, "A"), (14, 22, "B")) for m in ("M1", "M2")]
    stops = [stop(d, 9, 0, 9, 20 + d, machine=m) for d in range(2, 12) for m in ("M1", "M2")]
    before = line_report(periods, stops, start=t(7, 0), end=t(12, 0), line_id="L1")
    calls = []
    real = kpi._scan
    monkeypatch.setattr(kpi, "_scan", lambda ps, ss: calls.append(len(ps)) or real(ps, ss))
    rep = line_report(periods, stops, start=t(7, 0), end=t(12, 0), line_id="L1")
    assert len(calls) == 1, calls
    assert rep == before
