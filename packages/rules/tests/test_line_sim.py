"""Line simulation (brief 102): deterministic, seeded fluid-flow model of a serial line. Synthetic data only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from rules.kpi import Period, Stop
from rules.line_sim import (
    ENGINE_VERSION, LINE_SIM_SOURCE, Change, LineModel, LineSimInputError, Station, StopMode, apply_changes,
    build_model, calibrate, compare, model_version, payback_inputs_from_sim, percentile, simulate,
)
from rules.payback import PaybackInputs, Range, ValuePerMinute, calculate

UTC = timezone.utc


def station(key, cycle, stops=(), scrap=0.0, parallel=1, name=None):
    return Station(key=key, name=name or key, cycle_seconds=cycle, scrap_rate=scrap, parallel=parallel,
                   stops=list(stops))


def mode(code, per_hour, mean, cv=1.0):
    return StopMode(reason_code=code, label=code, events_per_hour=per_hour, mean_minutes=mean, cv=cv)


def line(*stations, buffers=None, ideal=None, week=2400.0):
    n = len(stations)
    return LineModel(name="Filler line 1", stations=list(stations),
                     buffers=list(buffers) if buffers is not None else [0] * (n - 1),
                     ideal_cycle_seconds=ideal or max(s.cycle_seconds for s in stations),
                     planned_minutes_per_week=week)


# ---- exact cases (no randomness in play) ----------------------------------------------------

def test_no_stops_runs_at_the_slowest_station():
    m = line(station("A", 3.0), station("B", 4.0), station("C", 2.0), ideal=3.0)
    r = simulate(m, horizon_minutes=600, replications=3, seed=7)
    # B limits the line: 600 min x 15 parts/min = 9000 good; OEE = 9000 x 3 s / 36000 s = 75 %
    assert r.good_units.p50 == pytest.approx(9000)
    assert r.oee.p10 == r.oee.p90 == pytest.approx(0.75)
    assert r.throughput_per_hour.p50 == pytest.approx(900)
    assert r.bottleneck.key == "B" and r.bottleneck.share == 1.0
    a = next(s for s in r.stations if s.key == "A")
    c = next(s for s in r.stations if s.key == "C")
    assert a.blocked == pytest.approx(0.25) and c.starved == pytest.approx(0.5)
    assert a.starved == 0 and c.blocked == 0


def test_scrap_reduces_good_output_and_quality():
    m = line(station("A", 3.0, scrap=0.1), station("B", 3.0, scrap=0.05))
    r = simulate(m, horizon_minutes=100, replications=1, seed=1)
    # A makes 20/min, 18 reach B, B makes 18/min of which 95 % are good.
    assert r.good_units.p50 == pytest.approx(100 * 18 * 0.95)
    assert r.oee.p50 == pytest.approx(100 * 18 * 0.95 * 3 / 6000)


def test_a_second_machine_doubles_a_station():
    m = line(station("A", 2.0), station("B", 4.0, parallel=2), ideal=2.0)
    r = simulate(m, horizon_minutes=60, replications=1, seed=1)
    assert r.good_units.p50 == pytest.approx(60 * 30)   # both stations run at 30 parts/min
    assert r.oee.p50 == pytest.approx(1.0)


def test_line_level_stops_halt_every_station():
    m = line(station("A", 6.0), station("B", 6.0))
    m = m.model_copy(update={"line_stops": [mode("POWER", 0.5, 12, cv=0.0)]})
    r = simulate(m, horizon_minutes=2400, replications=20, seed=3)
    # ~1 stop / 2 h of 12 min: availability about 120 / 132; OEE well below 1, above 0.8
    assert 0.8 < r.oee.p50 < 0.97


# ---- stops, buffers, determinism ------------------------------------------------------------

def _two_station(buffer):
    return line(station("Filler", 3.0, [mode("JAM", 1.0, 6)]),
                station("Capper", 3.0, [mode("TRQ", 0.5, 10)]), buffers=[buffer])


def test_same_seed_same_answer_and_seed_changes_samples():
    m = _two_station(200)
    a = simulate(m, horizon_minutes=2400, replications=10, seed=42)
    b = simulate(m, horizon_minutes=2400, replications=10, seed=42)
    c = simulate(m, horizon_minutes=2400, replications=10, seed=43)
    assert a.model_dump() == b.model_dump()
    assert a.replicate_oee != c.replicate_oee
    assert (a.seed, a.replications, a.engine_version) == (42, 10, ENGINE_VERSION)
    assert a.model_version == model_version(m) and a.model_version.startswith("m-")


def test_stops_lower_oee_and_ranges_are_ordered():
    r = simulate(_two_station(0), horizon_minutes=2400, replications=30, seed=5)
    assert r.oee.p10 <= r.oee.p50 <= r.oee.p90 < 1.0
    # coupled line, no buffer: availability ~ 1 - (6/60 + 5/60) share down -> OEE about 0.85
    assert 0.75 < r.oee.p50 < 0.92
    f = next(s for s in r.stations if s.key == "Filler")
    assert 0.05 < f.down < 0.16


def test_a_buffer_decouples_stops():
    no_buf = simulate(_two_station(0), horizon_minutes=4800, replications=20, seed=9)
    buf = simulate(_two_station(2000), horizon_minutes=4800, replications=20, seed=9)
    assert buf.oee.p50 > no_buf.oee.p50 + 0.02


def test_bottleneck_is_the_station_that_is_least_starved_or_blocked():
    m = line(station("Filler", 3.0, [mode("JAM", 0.2, 3)]),
             station("Labeller", 3.6, [mode("GLUE", 0.2, 3)]),
             station("Packer", 3.0, [mode("FILM", 0.2, 3)]), buffers=[100, 100])
    r = simulate(m, horizon_minutes=2400, replications=10, seed=11)
    assert r.bottleneck.key == "Labeller" and r.bottleneck.share >= 0.9
    assert r.bottleneck.name == "Labeller"


# ---- what-if ------------------------------------------------------------------------------

def test_apply_changes_returns_a_new_model_and_validates():
    m = _two_station(0)
    out = apply_changes(m, [
        Change(kind="reduce_stop", station="Filler", reason_code="JAM", reduction=0.5),
        Change(kind="cycle", station="Capper", cycle_seconds=2.5),
        Change(kind="buffer", buffer_index=0, capacity=500),
        Change(kind="add_machine", station="Capper", count=1),
        Change(kind="scrap", station="Filler", scrap_rate=0.01),
        Change(kind="reduce_stop", station="Capper", reduction=0.2, target="duration"),
    ])
    f, c = out.stations
    assert f.stops[0].events_per_hour == pytest.approx(0.5) and f.scrap_rate == 0.01
    assert c.cycle_seconds == 2.5 and c.parallel == 2 and out.buffers == [500]
    assert c.stops[0].mean_minutes == pytest.approx(8) and c.stops[0].events_per_hour == 0.5
    assert m.stations[0].stops[0].events_per_hour == 1.0          # the original is untouched
    with pytest.raises(LineSimInputError):
        apply_changes(m, [Change(kind="reduce_stop", station="Nope", reduction=0.5)])
    with pytest.raises(LineSimInputError):
        apply_changes(m, [Change(kind="reduce_stop", station="Filler", reason_code="XYZ", reduction=0.5)])
    with pytest.raises(LineSimInputError):
        apply_changes(m, [Change(kind="buffer", buffer_index=3, capacity=5)])
    with pytest.raises(LineSimInputError):
        apply_changes(m, [Change(kind="reduce_stop", station="Filler", reduction=1.5)])


def test_compare_pairs_the_seeds_and_reports_the_gain():
    base = _two_station(0)
    r = compare(base, [Change(kind="reduce_stop", station="Filler", reason_code="JAM", reduction=1.0)],
                horizon_minutes=2400, replications=20, seed=21)
    assert r.baseline.oee.p50 < r.scenario.oee.p50
    assert r.delta_oee_points.p10 > 0 and r.delta_oee_points.p10 <= r.delta_oee_points.p90
    assert r.delta_throughput_per_hour.p50 > 0
    assert r.recovered_minutes_per_week.p50 > 0
    # recovered minutes = extra good units x ideal cycle, scaled to the model's planned minutes per week
    extra = r.scenario.good_units.mean - r.baseline.good_units.mean
    assert r.recovered_minutes_per_week.mean == pytest.approx(extra * 3 / 60 * 2400 / 2400, abs=0.02)
    assert "OEE" in r.summary and "%" in r.summary
    assert r.changes[0].kind == "reduce_stop" and r.source == LINE_SIM_SOURCE


def test_no_op_change_gives_zero_delta():
    base = _two_station(100)
    r = compare(base, [Change(kind="buffer", buffer_index=0, capacity=100)], horizon_minutes=1200,
                replications=5, seed=2)
    assert r.delta_oee_points.p10 == r.delta_oee_points.p90 == 0


def test_bottleneck_shift_after_a_faster_cycle():
    m = line(station("Filler", 3.0), station("Labeller", 4.0), station("Packer", 3.5), ideal=3.0)
    r = compare(m, [Change(kind="cycle", station="Labeller", cycle_seconds=3.0)], horizon_minutes=600,
                replications=2, seed=1)
    assert r.baseline.bottleneck.key == "Labeller" and r.scenario.bottleneck.key == "Packer"
    assert r.bottleneck_shifted is True
    assert "Labeller" in r.summary and "Packer" in r.summary


def test_payback_inputs_from_simulated_recovered_minutes():
    base = PaybackInputs(loss_minutes_per_week=210, expected_reduction=Range(low=0.3, high=0.6),
                         parts_cost=Range.point(1000), labour_hours=Range.point(4),
                         value=ValuePerMinute(method="flat", rate_per_minute=20))
    got = payback_inputs_from_sim(base, Range(low=30, high=60))
    assert got.loss_minutes_per_week == 60 and got.expected_reduction == Range(low=0.5, high=1)
    res = calculate(got)
    assert res.recovered_minutes_per_week == Range(low=30, high=60)
    zero = payback_inputs_from_sim(base, Range(low=-5, high=0))
    assert zero.loss_minutes_per_week == 0 and zero.expected_reduction == Range(low=0, high=0)
    neg_low = payback_inputs_from_sim(base, Range(low=-10, high=40))
    assert neg_low.expected_reduction.low == 0 and neg_low.loss_minutes_per_week == 40


# ---- validation -----------------------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    dict(buffers=[0, 0]),                                     # wrong buffer count
    dict(stations=[]),
])
def test_model_validation(bad):
    m = _two_station(0)
    with pytest.raises(LineSimInputError):
        simulate(m.model_copy(update=bad), horizon_minutes=60, replications=1, seed=1)


def test_input_limits():
    m = _two_station(0)
    with pytest.raises(LineSimInputError):
        simulate(m, horizon_minutes=0, replications=1, seed=1)
    with pytest.raises(LineSimInputError):
        simulate(m, horizon_minutes=60, replications=0, seed=1)
    with pytest.raises(LineSimInputError):
        simulate(m, horizon_minutes=60, replications=10_000, seed=1)
    with pytest.raises(LineSimInputError):
        simulate(line(station("A", -1.0), station("B", 1.0)), horizon_minutes=60, replications=1, seed=1)
    with pytest.raises(LineSimInputError):
        simulate(line(station("A", 1.0, scrap=1.0), station("B", 1.0)), horizon_minutes=60, replications=1, seed=1)
    with pytest.raises(LineSimInputError):
        simulate(line(station("A", 1.0), station("A", 1.0)), horizon_minutes=60, replications=1, seed=1)


def test_percentile_interpolates():
    assert percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert percentile([0, 10], 0.1) == pytest.approx(1)
    assert percentile([7], 0.9) == 7


# ---- build from data + calibration -----------------------------------------------------------

def t(day, h, m=0):
    return datetime(2026, 11, day, h, m, tzinfo=UTC)


def _data():
    periods, stops = [], []
    for day in range(2, 9):    # 7 days, one 8 h shift each
        periods.append(Period(line_id="L1", machine_id=None, shift="A", start=t(day, 6), end=t(day, 14),
                              good=7800, scrap=200, ideal_cycle_seconds=3.0, ref=f"mes.csv row {day}"))
        stops.append(Stop(line_id="L1", machine_id="M1", start=t(day, 8), end=t(day, 8, 20), planned=False,
                          reason_code="JAM", reason_text="Bottle jam", ref="dt.csv"))
        stops.append(Stop(line_id="L1", machine_id="M1", start=t(day, 11), end=t(day, 11, 10), planned=False,
                          reason_code="JAM", reason_text="Bottle jam", ref="dt.csv"))
        stops.append(Stop(line_id="L1", machine_id="M2", start=t(day, 12), end=t(day, 12, 15), planned=False,
                          reason_code="TRQ", reason_text="Torque", ref="dt.csv"))
        stops.append(Stop(line_id="L1", machine_id="M2", start=t(day, 9), end=t(day, 9, 30), planned=True,
                          reason_code="CIP", reason_text="Clean", ref="dt.csv"))
        stops.append(Stop(line_id="L1", machine_id=None, start=t(day, 13), end=t(day, 13, 5), planned=False,
                          reason_code="AIR", reason_text="Low air", ref="dt.csv"))
    return periods, stops


def test_build_model_from_production_and_downtime():
    periods, stops = _data()
    m = build_model([("M1", "Filler"), ("M2", "Capper")], periods, stops, start=t(2, 0), end=t(9, 0),
                    line_id="L1", name="Filler line 1")
    assert [s.key for s in m.stations] == ["M1", "M2"] and m.buffers == [0]
    f, c = m.stations
    jam = f.stops[0]
    assert (jam.reason_code, jam.observed_events, jam.observed_minutes) == ("JAM", 14, 210)
    assert jam.mean_minutes == pytest.approx(15)
    assert jam.cv == pytest.approx(5 / 15, abs=1e-4)                   # durations 20 and 10 min
    # operating hours of the filler = planned production (450 min x 7) - its own 30 min x 7
    assert jam.events_per_hour == pytest.approx(14 / ((450 - 30) * 7 / 60))
    assert c.stops[0].reason_code == "TRQ"
    assert [x.reason_code for x in m.line_stops] == ["AIR"]
    assert m.actual is not None and m.actual.oee == pytest.approx(7800 * 3 / 60 / 450)
    assert m.planned_minutes_per_week == pytest.approx(450 * 7)
    assert m.ideal_cycle_seconds == 3.0
    # running cycle = ideal / performance; scrap from the line counts goes to the last station
    assert f.cycle_seconds == pytest.approx(3.0 / m.actual.performance, rel=1e-3)
    assert c.scrap_rate == pytest.approx(200 / 8000) and f.scrap_rate == 0
    assert any("buffer" in x.lower() for x in m.missing)
    assert f.sources["cycle_seconds"].startswith("data")


def test_build_model_without_data_flags_what_is_missing():
    m = build_model([("M1", "Filler")], [], [], start=t(2, 0), end=t(9, 0), line_id="L1", name="Line")
    assert m.actual is None and m.stations[0].stops == []
    assert any("cycle" in x.lower() for x in m.missing) and any("production" in x.lower() for x in m.missing)


def test_build_model_needs_machines():
    with pytest.raises(LineSimInputError):
        build_model([], [], [], start=t(2, 0), end=t(9, 0))


def test_calibration_against_last_month():
    periods, stops = _data()
    m = build_model([("M1", "Filler"), ("M2", "Capper")], periods, stops, start=t(2, 0), end=t(9, 0),
                    line_id="L1", name="Filler line 1")
    cal = calibrate(m, replications=10, seed=4)
    assert cal.status == "calibrated", cal.message
    assert abs(cal.deviation_points) <= cal.tolerance_points == 5.0
    assert cal.actual_oee == pytest.approx(m.actual.oee)
    assert cal.model_version == model_version(m) and cal.seed == 4

    off = m.model_copy(update={"stations": [m.stations[0].model_copy(update={"cycle_seconds": 6.0}),
                                            m.stations[1]]})
    bad = calibrate(off, replications=5, seed=4)
    assert bad.status == "not_calibrated" and "not calibrated" in bad.message.lower()

    none = calibrate(build_model([("M1", "Filler")], [], [], start=t(2, 0), end=t(9, 0)), replications=2, seed=1)
    assert none.status == "no_data"


def test_runs_too_big_for_a_request_are_refused():
    heavy = line(*[station(f"S{i}", 3.0, [mode(f"R{k}", 5, 2) for k in range(5)]) for i in range(10)])
    with pytest.raises(LineSimInputError, match="too big"):
        simulate(heavy, horizon_minutes=31 * 24 * 60, replications=200, seed=1)
