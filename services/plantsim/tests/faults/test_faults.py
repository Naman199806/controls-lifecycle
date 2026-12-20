"""Each real-plant fault: the live numbers (284) and the shift OEE stay correct, and the guards that fired are on the log."""
from datetime import date, datetime, time, timedelta, timezone

import pytest
from rules.ingest_guards import (CounterRule, GuardLog, Reading, Shift, ShiftCalendar, TagSpec, apply_spec, guard_machine,
                                 health_rows, local_to_utc, spans_with_unknown)
from rules.live_kpi import MachineLive, StateSpan, live_machine_oee

from plantsim.faults import MODES, apply_fault, clean_run, dst_night

IDEAL = 0.6
LINE = "line1"
M = "m1"


def readings(rs, upto=None):
    return [Reading(r.ts, r.value, r.received_at) for r in rs if upto is None or (r.received_at or r.ts) <= upto]


def guarded(fr, as_of, **kw):
    s = fr.streams
    rule = lambda: CounterRule(bits=fr.bits, max_per_second=fr.truth.spec.rate_per_min / 60.0, shift_boundaries=fr.boundaries)  # noqa: E731
    spec = TagSpec("GoodCount", scale=fr.scale)
    rspec = TagSpec("RejectCount", scale=fr.scale)
    return guard_machine(M, states=readings(s["State"], as_of), good=readings(s["GoodCount"], as_of),
                         reject=readings(s["RejectCount"], as_of), window_end=as_of, ideal_cycle_seconds=IDEAL,
                         interval_s=fr.tick_seconds, good_spec=spec, reject_spec=rspec,
                         speed=readings(s["Speed"], as_of), speed_spec=TagSpec("Speed", "parts/min", physical_min=0, physical_max=250), good_rule=rule(), reject_rule=rule(), **kw)


def truth_machine(fr, as_of, gaps):
    t = fr.truth
    spans = [StateSpan(M, s.state, s.start, min(s.end, as_of), reason_code=s.reason_code) for s in t.segments if s.start < as_of]
    spans = spans_with_unknown(spans, gaps, as_of)
    good, scrap = t.counts_at(as_of)
    for g in gaps:                                         # parts made while we could not see are not in the live figure
        gg, gs = t.counts_at(min(g.end, as_of))
        g0, s0 = t.counts_at(g.start)
        good, scrap = good - (gg - g0), scrap - (gs - s0)
    return MachineLive(M, spans, good, scrap, IDEAL)


def oee(m, fr, as_of):
    return live_machine_oee(LINE, m, shift_start=fr.truth.start, shift_end=fr.end, as_of=as_of).oee


def check_run(fr, as_of):
    g = guarded(fr, as_of)
    ref = truth_machine(fr, as_of, g.gaps)
    assert (g.machine.good, g.machine.scrap) == (ref.good, ref.scrap), fr.note
    a, b = oee(g.machine, fr, as_of), oee(ref, fr, as_of)
    for k in ("availability", "performance", "quality", "oee"):
        assert getattr(a, k) == pytest.approx(getattr(b, k), abs=1e-9), (fr.fault, k)
    assert a.inputs.planned_production_minutes == pytest.approx(b.inputs.planned_production_minutes)
    return g


MID = lambda fr: fr.truth.start + timedelta(hours=3)    # noqa: E731  (a counter tick: readings exist exactly here)
FAULTS = sorted(MODES)


def test_clean_stream_fires_nothing_and_matches_the_truth():
    fr = clean_run()
    for as_of in (MID(fr), fr.end):
        g = check_run(fr, as_of)
        assert not g.log.fired and g.unknown_minutes == 0


@pytest.mark.parametrize("name", FAULTS)
def test_live_and_shift_oee_stay_correct_at_mid_shift_and_at_the_end(name):
    fr = apply_fault(name)
    for as_of in (MID(fr), fr.end):
        g = check_run(fr, as_of)
    end_codes = g.log.codes()
    assert fr.expect <= end_codes, f"{name}: expected {sorted(fr.expect)}, fired {sorted(end_codes)}"


@pytest.mark.parametrize("name", FAULTS)
def test_every_guard_that_fired_is_listed_for_data_health(name):
    fr = apply_fault(name)
    g = guarded(fr, fr.end)
    rows = {r["code"]: r for r in health_rows(g.log)}
    assert set(rows) == g.log.codes() and all(r["rule"] and r["count"] >= 1 for r in rows.values())


def test_rollover_is_counted_with_its_width_as_the_reason():
    for name, reason in (("counter_rollover_16", "16_bit"), ("counter_rollover_32", "32_bit")):
        fr = apply_fault(name)
        assert guarded(fr, fr.end).log.reasons("counter_rollover") == [reason, reason] or \
            guarded(fr, fr.end).log.reasons("counter_rollover")[0] == reason


def test_rollover_is_found_with_no_declared_width_too():
    for name in ("counter_rollover_16", "counter_rollover_32"):
        fr = apply_fault(name)
        g = guard_machine(M, states=readings(fr.streams["State"]), good=readings(fr.streams["GoodCount"]),
                          reject=readings(fr.streams["RejectCount"]), window_end=fr.end, ideal_cycle_seconds=IDEAL, interval_s=240)
        assert g.machine.good == fr.truth.counts_at(fr.end)[0] and "counter_rollover" in g.log.codes()


def test_shift_reset_is_named_a_shift_reset_and_a_reboot_is_a_restart():
    fr = apply_fault("counter_shift_reset")
    assert set(guarded(fr, fr.end).log.reasons("counter_reset")) == {"shift_reset"}
    fr = apply_fault("plc_reboot")
    assert set(guarded(fr, fr.end).log.reasons("counter_reset")) == {"restart"}


def test_a_backwards_count_is_a_problem_and_never_negative_production():
    fr = apply_fault("counter_backwards")
    g = guarded(fr, fr.end)
    assert [f.severity for f in g.log.fired if f.code == "counter_backwards"] == ["problem"]
    assert g.machine.good == fr.truth.counts_at(fr.end)[0]


def test_nothing_is_ever_counted_as_stopped_or_running_while_the_plc_was_down():
    for name in ("plc_reboot", "link_gap"):
        fr = apply_fault(name)
        g = guarded(fr, fr.end)
        a, b = fr.outage
        assert g.gaps and g.gaps[0].start <= a and g.gaps[0].end >= b
        assert g.gaps[0].seconds <= (b - a).total_seconds() + 2 * fr.tick_seconds
        unknown = [s for s in g.machine.spans if s.state == "unknown"]
        assert unknown and all(s.planned and s.reason_code == "UNKNOWN_DATA" for s in unknown)
        for s in g.machine.spans:
            if s.state != "unknown":
                assert not (s.start < g.gaps[0].end and (s.end or fr.end) > g.gaps[0].start)   # no other state inside the gap
        assert g.unknown_minutes == pytest.approx(g.gaps[0].seconds / 60)


def test_a_gap_makes_the_figure_say_how_much_it_could_not_see():
    fr = apply_fault("link_gap", minutes=25)
    g = guarded(fr, fr.end)
    live = live_machine_oee(LINE, g.machine, shift_start=fr.truth.start, shift_end=fr.end, as_of=fr.end).oee
    full = fr.truth.run_seconds(fr.end) and (fr.end - fr.truth.start).total_seconds() / 60
    assert live.inputs.planned_production_minutes == pytest.approx(full - g.unknown_minutes)
    assert g.unattributed > 0                                          # the counter step across the gap is reported, not added


def test_duplicates_and_late_readings_are_dropped_idempotently_end_to_end():
    for name in ("duplicate_readings", "out_of_order"):
        fr = apply_fault(name)
        once = guarded(fr, fr.end)
        twice_streams = {k: v + v for k, v in fr.streams.items()}
        from dataclasses import replace
        again = guarded(replace(fr, streams=twice_streams), fr.end)
        assert (once.machine.good, once.machine.scrap) == (again.machine.good, again.machine.scrap)
        assert once.machine.spans == again.machine.spans


def test_the_clock_drift_is_reported_with_its_size():
    fr = apply_fault("clock_drift", minutes=7)
    f = [f for f in guarded(fr, fr.end).log.fired if f.code == "clock_drift_corrected"]
    assert f and {x.amount for x in f} == {420.0}


def test_speed_in_the_wrong_unit_is_held_as_suspect_and_not_used():
    fr = apply_fault("speed_unit_change")
    spec = TagSpec("Speed", "parts/min", physical_min=0, physical_max=250)
    res = apply_spec(spec, readings(fr.streams["Speed"]), log := GuardLog())
    cut = fr.truth.start + timedelta(minutes=240)
    assert res.suspect and all(r.ts >= cut and r.value >= 6000 for r in res.suspect)
    assert set(r.value for r in res.used) <= {0.0, 100.0}
    assert log.codes() == {"value_suspect"}


def test_counters_in_tenths_come_out_in_parts_with_the_tag_scale():
    fr = apply_fault("counts_in_tenths")
    assert check_run(fr, fr.end).machine.good == fr.truth.counts_at(fr.end)[0]
    wrong = guard_machine(M, states=readings(fr.streams["State"]), good=readings(fr.streams["GoodCount"]),
                          reject=readings(fr.streams["RejectCount"]), window_end=fr.end, ideal_cycle_seconds=IDEAL, interval_s=240)
    assert wrong.machine.good == 10 * fr.truth.counts_at(fr.end)[0]    # without the scale the figure is 10 times out


# ---- clock changes -------------------------------------------------------------------------------------------------

CHI = "America/Chicago"
CAL = ShiftCalendar(CHI, [Shift("Night", time(22, 0), time(6, 0)), Shift("Day", time(6, 0), time(14, 0)),
                          Shift("Evening", time(14, 0), time(22, 0))])


def utc_streams(fr, log):
    """Naive local stamps from all tags together, in arrival order, to UTC."""
    flat = sorted(((r.received_at, k, i, r) for k, v in fr.streams.items() for i, r in enumerate(v)), key=lambda x: (x[0], x[1], x[2]))
    stamps = local_to_utc([r.ts for _a, _k, _i, r in flat], fr.local_zone, log=log)
    out = {k: [] for k in fr.streams}
    for (_a, k, _i, r), ts in zip(flat, stamps):
        out[k].append(Reading(ts, r.value))
    return out


@pytest.mark.parametrize("name,hours,fires", [("dst_march", 7, set()), ("dst_november", 9, {"local_time_ambiguous"})])
def test_clock_change_night_shift_is_the_real_length_and_oee_is_correct(name, hours, fires):
    fr = apply_fault(name)
    log = GuardLog()
    s = utc_streams(fr, log)
    assert fires <= log.codes() and "local_time_missing" not in log.codes()
    # the calendar finds the real shift window from any instant in it, across midnight
    name_, a, b = CAL.window_for(fr.truth.start + timedelta(hours=3))
    assert (name_, a, b) == ("Night", fr.truth.start, fr.end) and (b - a) == timedelta(hours=hours)
    g = guard_machine(M, states=s["State"], good=s["GoodCount"], reject=s["RejectCount"], window_end=b, ideal_cycle_seconds=IDEAL, interval_s=240)
    assert not g.gaps and not g.log.codes() - {"counter_reset"}
    ref = truth_machine(fr, b, [])
    assert (g.machine.good, g.machine.scrap) == (ref.good, ref.scrap)
    live = live_machine_oee(LINE, g.machine, shift_start=a, shift_end=b, as_of=b).oee
    want = live_machine_oee(LINE, ref, shift_start=a, shift_end=b, as_of=b).oee
    assert live.inputs.planned_production_minutes == hours * 60
    assert live.oee == pytest.approx(want.oee, abs=1e-9)


def test_the_two_clock_change_nights_have_different_planned_time_in_the_same_calendar():
    spring = [w for w in CAL.windows(date(2026, 3, 7)) if w[0] == "Night"][0]
    autumn = [w for w in CAL.windows(date(2026, 10, 31)) if w[0] == "Night"][0]
    assert (spring[2] - spring[1], autumn[2] - autumn[1]) == (timedelta(hours=7), timedelta(hours=9))


def test_an_ordinary_night_crossing_midnight_is_8_hours_and_belongs_to_the_day_it_starts():
    fr = dst_night(date(2026, 4, 14))
    assert fr.end - fr.truth.start == timedelta(hours=8)
    assert CAL.window_for(fr.truth.start + timedelta(hours=5))[1:] == (fr.truth.start, fr.end)
