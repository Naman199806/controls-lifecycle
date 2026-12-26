"""Brief 214: each check on its own, with small synthetic series."""
from datetime import datetime, timedelta, timezone

import pytest

from rules import data_quality as dq

T0 = datetime(2026, 3, 10, 6, 0, tzinfo=timezone.utc)
GOOD = dq.SignalSpec("plc/Good", "m1", "good_count", "Filler")
REJ = dq.SignalSpec("plc/Reject", "m1", "reject_count", "Filler")
SPEED = dq.SignalSpec("plc/Speed", "m1", "speed", "Filler")
STATE = dq.SignalSpec("plc/State", "m1", "run_state", "Filler")


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def series(values, step=1.0, start=0.0):
    return [dq.Sample(at(start + i * step), v) for i, v in enumerate(values)]


def codes(findings):
    return [f.code for f in findings]


def test_clean_counter_has_no_findings():
    ss = series(range(0, 600, 10))
    assert dq.check_signal(GOOD, ss, now=at(59), producing=[(at(0), at(60))]) == []


def test_expected_period_is_the_median_and_defaults_with_little_data():
    assert dq.expected_period(series([1, 2, 3, 4], step=2)) == 120.0
    assert dq.expected_period(series([1])) == dq.DEFAULT_PERIOD_S


def test_no_update_for_five_periods_is_frozen_and_ongoing():
    ss = series(range(10), step=1)               # reports every minute, last at minute 9
    f = dq.check_signal(GOOD, ss, now=at(20))    # 11 min of silence = 11 periods
    assert codes(f) == ["frozen"] and f[0].ongoing and f[0].start == at(9)


def test_silence_under_the_limit_is_not_frozen():
    ss = series(range(10), step=1)
    assert dq.check_signal(GOOD, ss, now=at(13)) == []


def test_same_value_while_running_is_frozen_only_with_a_running_window():
    ss = series([100] * 30, step=1)
    assert dq.check_signal(GOOD, ss, now=at(29)) == []             # we do not know the machine ran
    f = dq.check_signal(GOOD, ss, now=at(29), producing=[(at(0), at(30))])
    assert codes(f) == ["frozen"] and f[0].producing and f[0].ongoing


def test_same_value_while_stopped_is_fine():
    ss = series([100] * 30, step=1)
    assert dq.check_signal(GOOD, ss, now=at(29), producing=[(at(40), at(50))]) == []


def test_a_counter_that_resumed_is_a_closed_frozen_run():
    ss = series([5] * 20 + list(range(6, 16)), step=1)
    f = dq.check_signal(GOOD, ss, now=at(29), producing=[(at(0), at(30))])
    assert codes(f) == ["frozen"] and not f[0].ongoing and f[0].end == at(19)


def test_reject_counter_may_sit_at_zero():
    ss = series([0] * 30, step=1)
    assert dq.check_signal(REJ, ss, now=at(29), producing=[(at(0), at(30))]) == []


def test_gap_between_values():
    ss = series(range(5)) + series(range(5, 10), start=15)         # nothing from minute 4 to 15
    f = dq.check_signal(SPEED, ss, now=at(24))
    assert codes(f) == ["gap"] and (f[0].start, f[0].end) == (at(4), at(15))


def test_state_signal_is_event_driven_so_no_gap_or_frozen():
    ss = [dq.Sample(at(0), 1), dq.Sample(at(120), 0)]
    assert dq.check_signal(STATE, ss, now=at(240)) == []


def test_counter_reset_is_a_note_and_never_negative_production():
    ss = series([100, 110, 120, 0, 10, 20])
    deltas, events = dq.counter_deltas(ss)
    assert all(d >= 0 for _t, d in deltas) and sum(d for _t, d in deltas) == 20 + 0 + 10 + 10
    f = dq.check_signal(GOOD, ss, now=at(6))
    assert codes(f) == ["counter_reset"] and f[0].severity == "note"


def test_counter_rollover_16_bit_counts_the_wrap():
    ss = series([65_500, 65_530, 20])
    deltas, events = dq.counter_deltas(ss)
    assert [e.kind for e in events] == ["rollover"]
    assert deltas[-1][1] == 65_536 - 65_530 + 20
    assert codes(dq.check_signal(GOOD, ss, now=at(3))) == ["counter_rollover"]


def test_declared_counter_max_is_used():
    ss = series([990, 995, 3])
    _d, events = dq.counter_deltas(ss, counter_max=999)
    assert [e.kind for e in events] == ["rollover"]


def test_small_step_back_is_a_problem_and_counts_nothing():
    ss = series([100, 110, 105, 115])
    deltas, events = dq.counter_deltas(ss)
    assert [e.kind for e in events] == ["backwards"] and dict(deltas)[at(2)] == 0.0
    f = dq.check_signal(GOOD, ss, now=at(4))
    assert codes(f) == ["counter_backwards"] and f[0].severity == "problem" and f[0].fix == "mapping"


def test_negative_count_and_huge_speed_are_outside_limits():
    f = dq.check_signal(GOOD, series([1, 2, -5, 3]), now=at(4))
    assert "out_of_range" in codes(f)
    spec = dq.SignalSpec("plc/Speed", "m1", "speed", limits=dq.Limits(min=0, max=600))
    f = dq.check_signal(spec, series([300, 310, 1e12, 305]), now=at(4))
    assert codes(f) == ["out_of_range"] and "0 to 600" in f[0].detail


def test_values_inside_limits_pass():
    spec = dq.SignalSpec("plc/Speed", "m1", "speed", limits=dq.Limits(min=0, max=600))
    assert dq.check_signal(spec, series([0, 300, 600]), now=at(3)) == []


def test_bad_quality_run_is_one_finding_and_is_not_used():
    ss = series([10, 20, None, None, 30, 40])
    f = dq.check_signal(GOOD, ss, now=at(6))
    assert codes(f) == ["bad_quality"] and f[0].count == 2 and f[0].end == at(4)


def test_future_timestamp_from_received_at():
    ss = [dq.Sample(at(i), i * 10, received_at=at(i) - timedelta(minutes=3)) for i in range(4)]
    f = dq.check_signal(GOOD, ss, now=at(4))
    assert codes(f) == ["future_timestamp"] and f[0].count == 4


def test_small_skew_is_fine_and_late_replay_is_fine():
    ss = [dq.Sample(at(0), 1, received_at=at(0) - timedelta(seconds=30)),
          dq.Sample(at(1), 2, received_at=at(500))]            # buffered for hours: old, not future
    assert "future_timestamp" not in codes(dq.check_signal(GOOD, ss, now=at(600)))


def test_clock_drift_over_two_minutes():
    assert dq.check_clock(60, now=T0) == []
    f = dq.check_clock(-180, now=T0)
    assert codes(f) == ["clock_drift"] and "ahead" in f[0].detail


def test_duplicate_stops():
    a = dq.StopRef("m1", at(10), at(20))
    f = dq.check_duplicate_stops([a, dq.StopRef("m1", at(10) + timedelta(seconds=1), at(20))], now=at(60))
    assert codes(f) == ["duplicate_stop"]
    assert dq.check_duplicate_stops([a, dq.StopRef("m1", at(30), at(35))], now=at(60)) == []
    assert dq.check_duplicate_stops([a, dq.StopRef("m2", at(10), at(20))], now=at(60)) == []
    inside = dq.check_duplicate_stops([a, dq.StopRef("m1", at(12), at(15))], now=at(60))
    assert codes(inside) == ["duplicate_stop"]


def test_running_windows_hold_until_the_next_reading():
    st = [dq.Sample(at(0), 1), dq.Sample(at(10), 0), dq.Sample(at(20), 1)]
    assert dq.running_windows(st, at(30)) == [(at(0), at(10)), (at(20), at(30))]


def _quality(specs, data, now):
    return dq.assess(specs, data, start=at(0), end=now, now=now)


def test_trust_trusted_when_clean():
    specs = [STATE, GOOD, REJ]
    data = {STATE.address: [dq.Sample(at(0), 1)], GOOD.address: series(range(0, 60, 2)),
            REJ.address: series([0] * 30)}
    a = _quality(specs, data, at(30))
    assert {k: t.status for k, t in a.kpis.items()} == {k: "trusted" for k in dq.KPIS}


def test_trust_not_enough_data_when_a_role_is_not_mapped_or_silent():
    a = _quality([STATE], {STATE.address: [dq.Sample(at(0), 1)]}, at(30))
    assert a.kpis["availability"].status == "trusted"
    q = a.kpis["quality"]
    assert q.status == "not_enough_data" and "reject count" in q.reasons[0]
    b = _quality([STATE, GOOD], {STATE.address: [dq.Sample(at(0), 1)]}, at(30))
    assert b.kpis["performance"].status == "not_enough_data"


def test_trust_check_shows_the_gap_and_never_fills_it():
    specs = [STATE, GOOD, REJ]
    good = series(range(0, 10)) + series(range(10, 20), start=25)
    data = {STATE.address: [dq.Sample(at(0), 1)], GOOD.address: good, REJ.address: series([0] * 30)}
    a = _quality(specs, data, at(36))
    t = a.kpis["performance"]
    assert t.status == "check" and t.gaps == ((at(9), at(25)),) and t.minutes_affected == 16.0
    assert a.kpis["availability"].status == "trusted"
    assert "gap" in t.reasons[0].lower()


def test_notes_do_not_make_a_kpi_untrusted():
    specs = [STATE, GOOD, REJ]
    data = {STATE.address: [dq.Sample(at(0), 1)], GOOD.address: series([100, 110, 0, 10]),
            REJ.address: series([0, 0, 0, 0])}
    a = _quality(specs, data, at(4))
    assert [f.code for f in a.findings] == ["counter_reset"]
    assert a.kpis["oee"].status == "trusted"


def test_frozen_alert_only_while_running_and_ongoing():
    specs = [STATE, GOOD]
    data = {STATE.address: [dq.Sample(at(0), 1)], GOOD.address: series([100] * 30)}
    a = _quality(specs, data, at(29))
    alerts = dq.frozen_alerts(a.findings)
    assert len(alerts) == 1 and alerts[0].key.startswith("frozen:plc/Good:")
    stopped = {STATE.address: [dq.Sample(at(0), 0)], GOOD.address: series([100] * 30)}
    assert dq.frozen_alerts(_quality(specs, stopped, at(29)).findings) == []


def test_key_is_stable_while_the_episode_goes_on():
    specs = [STATE, GOOD]
    data = {STATE.address: [dq.Sample(at(0), 1)], GOOD.address: series([100] * 30)}
    k1 = dq.frozen_alerts(_quality(specs, data, at(29)).findings)[0].key
    data2 = {STATE.address: [dq.Sample(at(0), 1)], GOOD.address: series([100] * 40)}
    k2 = dq.frozen_alerts(_quality(specs, data2, at(39)).findings)[0].key
    assert k1 == k2


@pytest.mark.parametrize("code", dq.CODES)
def test_every_code_has_a_title(code):
    assert dq.TITLES[code]


def test_a_source_clock_that_runs_behind_is_said():
    """Brief 345: a PLC 7 minutes behind was shown 7 minutes early, and nothing said so."""
    spec = dq.SignalSpec("a", "m1", "good_count", "Filler")
    late = [dq.Sample(at(i), 100 + i, at(i + 7)) for i in range(30)]
    got = dq.assess([spec], {"a": late}, start=at(0), end=at(40), now=at(37))
    (f,) = [f for f in got.findings if f.code == "clock_behind"]
    assert "7 min" in f.detail and f.machine_id == "m1" and got.kpis["performance"].status != "trusted"


def test_values_replayed_after_an_outage_are_not_a_slow_clock():
    spec = dq.SignalSpec("a", "m1", "good_count", "Filler")
    replay = [dq.Sample(at(i), 100 + i, at(20)) for i in range(20)] + [dq.Sample(at(20 + i), 120 + i, at(20 + i))
                                                                       for i in range(10)]
    got = dq.assess([spec], {"a": replay}, start=at(0), end=at(30), now=at(30))
    assert not [f for f in got.findings if f.code == "clock_behind"]
