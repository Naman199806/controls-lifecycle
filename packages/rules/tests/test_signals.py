"""rules.signals (brief 113): live signals -> run/stop events -> OEE, downtime by reason, MTBF / MTTR.

Every number here is worked by hand in the comments. Synthetic signals only.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from rules import signals as sg
from rules.kpi import KPI_SOURCE
from rules.shift import ShiftWindow

UTC = timezone.utc


def t(h, m=0, s=0, day=1):
    return datetime(2026, 12, day, h, m, s, tzinfo=UTC)


def sig(role, ts, value, machine="M1"):
    return sg.Signal(machine_id=machine, role=role, ts=ts, value=value, ref=f"{machine}/{role}@{ts:%H:%M:%S}")


M1 = sg.MachineConfig(machine_id="M1", line_id="L1", ideal_cycle_seconds=2.0,
                      reasons={"F12": "Jam at infeed"}, planned_codes=frozenset({"CO"}))

# The hand-worked two hours (06:00-08:00) of filler M1:
#   06:00 running . 06:30 faulted (F12, unplanned) . 06:40 running . 07:10 stopped (CO, planned) . 07:30 running
#   good counter 1000 -> 1700 (07:00) -> 2300 (08:00); reject counter 50 -> 60 (07:00) -> 60 (08:00)
TWO_HOURS = [
    sig("run_state", t(6), 1),
    sig("good_count", t(6), 1000), sig("reject_count", t(6), 50),
    sig("fault_code", t(6, 29, 59), "F12"), sig("run_state", t(6, 30), 3),
    sig("fault_code", t(6, 40), ""), sig("run_state", t(6, 40), 1),
    sig("good_count", t(7), 1700), sig("reject_count", t(7), 60),
    sig("fault_code", t(7, 9, 59), "CO"), sig("run_state", t(7, 10), 0),
    sig("fault_code", t(7, 30), ""), sig("run_state", t(7, 30), 1),
    sig("good_count", t(8), 2300), sig("reject_count", t(8), 60),
]


# ---- state rules ----------------------------------------------------------------------------

def test_default_state_rule_reads_numbers_booleans_and_words():
    r = sg.DEFAULT_STATE_RULE
    assert [r.classify(v) for v in (1, True, "Running", "RUN")] == ["running"] * 4
    assert [r.classify(v) for v in (0, False, "stopped")] == ["stopped"] * 3
    assert r.classify(3) == "faulted" and r.classify("Fault") == "faulted"
    assert r.classify(2) == "idle" and r.classify("starved") == "idle"
    assert r.classify("banana") is None and r.classify(None) is None and r.classify(7.5) is None


def test_custom_state_rule_and_validation():
    r = sg.StateRule(running=("PRODUCING",), stopped=("OFF",), faulted=("E",), idle=())
    assert r.classify("producing") == "running" and r.classify("e") == "faulted" and r.classify(1) is None
    with pytest.raises(ValueError, match="more than one state"):
        sg.StateRule(running=("1",), stopped=("1",))


# ---- events ---------------------------------------------------------------------------------

def test_state_changes_become_run_and_stop_events_with_reasons():
    evs = sg.build_events(TWO_HOURS, [M1], start=t(6), end=t(8))
    got = [(e.state, e.start, e.end, e.reason_code, e.reason_text, e.planned) for e in evs]
    assert got == [
        ("running", t(6), t(6, 30), None, None, False),
        ("faulted", t(6, 30), t(6, 40), "F12", "Jam at infeed", False),
        ("running", t(6, 40), t(7, 10), None, None, False),
        ("stopped", t(7, 10), t(7, 30), "CO", None, True),         # a planned code: changeover
        ("running", t(7, 30), t(8), None, None, False),
    ]
    fault = evs[1]
    assert fault.minutes == 10
    assert fault.refs == ["M1/run_state@06:30:00", "M1/fault_code@06:29:59"]   # traceable to raw signals


def test_fault_code_arriving_just_after_the_stop_is_its_reason():
    s = [sig("run_state", t(6), 1), sig("run_state", t(6, 10), 3), sig("fault_code", t(6, 10, 3), "F12"),
         sig("run_state", t(6, 20), 1)]
    evs = sg.build_events(s, [M1], start=t(6), end=t(6, 30))
    assert evs[1].reason_code == "F12" and evs[1].reason_text == "Jam at infeed"
    late = [sig("run_state", t(6), 1), sig("run_state", t(6, 10), 3), sig("fault_code", t(6, 11), "F12")]
    assert sg.build_events(late, [M1], start=t(6), end=t(6, 30))[1].reason_code is None   # past the 5 s grace


def test_repeats_unknown_values_and_lookback():
    s = [sig("run_state", t(5, 50), 1),                       # before the window: the state at 06:00
         sig("run_state", t(6, 5), 1), sig("run_state", t(6, 6), "banana"),
         sig("run_state", t(6, 15), 0), sig("run_state", t(6, 16), 0)]
    evs = sg.build_events(s, [M1], start=t(6), end=t(6, 30))
    assert [(e.state, e.start, e.end) for e in evs] == [("running", t(6), t(6, 15)), ("stopped", t(6, 15), t(6, 30))]
    assert evs[1].reason_code is None and not evs[1].planned


def test_no_state_before_the_first_signal_and_other_machines_ignored():
    s = [sig("run_state", t(6, 10), 1), sig("run_state", t(6, 12), 0, machine="M9")]
    evs = sg.build_events(s, [M1], start=t(6), end=t(6, 30))
    assert [(e.state, e.start) for e in evs] == [("running", t(6, 10))]


def test_idle_is_an_unplanned_stop():
    s = [sig("run_state", t(6), 1), sig("run_state", t(6, 10), 2), sig("run_state", t(6, 15), 1)]
    evs = sg.build_events(s, [M1], start=t(6), end=t(6, 30))
    assert evs[1].state == "idle" and evs[1].reason_text == sg.IDLE_TEXT and not evs[1].planned
    stops = sg.to_stops(evs, [M1])
    assert len(stops) == 1 and stops[0].reason_text == sg.IDLE_TEXT


# ---- periods and counts -----------------------------------------------------------------------

def test_periods_split_on_hours_and_keep_inside_shifts():
    assert [(a, b, lab) for a, b, lab in sg.split_periods(t(6, 30), t(8))] == [
        (t(6, 30), t(7), None), (t(7), t(8), None)]
    shifts = [ShiftWindow(name="Early", day=t(6).date(), start=t(6), end=t(7, 30))]
    assert [(a, b, lab) for a, b, lab in sg.split_periods(t(5), t(8), shifts=shifts)] == [
        (t(6), t(7), "Early"), (t(7), t(7, 30), "Early")]            # 05-06 and 07:30-08 are off shift


def test_counter_deltas_go_to_the_period_they_end_in():
    counts = sg.count_periods(TWO_HOURS, [M1], sg.split_periods(t(6), t(8)))
    assert [(c.start, c.good, c.reject) for c in counts] == [(t(6), 700, 10), (t(7), 600, 0)]
    assert counts[0].refs == ["M1/good_count@06:00:00", "M1/good_count@07:00:00"]
    assert counts[0].ideal_cycle_seconds == 2.0


def test_counter_reset_counts_the_new_value():
    s = [sig("good_count", t(6, 1), 100), sig("good_count", t(6, 2), 150), sig("good_count", t(6, 3), 20),
         sig("good_count", t(6, 4), 40)]
    (c,) = sg.count_periods(s, [M1], sg.split_periods(t(6), t(7)))
    assert c.good == 50 + 20 + 20 and c.resets == 1


def test_non_numeric_counts_are_skipped():
    s = [sig("good_count", t(6, 1), 10), sig("good_count", t(6, 2), "n/a"), sig("good_count", t(6, 3), 15)]
    (c,) = sg.count_periods(s, [M1], sg.split_periods(t(6), t(7)))
    assert c.good == 5 and c.skipped == 1


# ---- KPIs: the hand-worked example ---------------------------------------------------------------

def test_oee_downtime_and_mtbf_from_signals():
    rep = sg.report(TWO_HOURS, [M1], start=t(6), end=t(8))
    (m,) = rep.machines
    i = m.oee.inputs
    # 120 min; 20 planned (changeover) -> 100 planned production; 10 unplanned (jam) -> 90 run.
    assert (i.period_minutes, i.planned_downtime_minutes, i.planned_production_minutes) == (120, 20, 100)
    assert (i.unplanned_downtime_minutes, i.run_minutes) == (10, 90)
    assert (i.good_count, i.scrap_count, i.total_count) == (1300, 10, 1310)
    assert m.oee.availability == pytest.approx(0.9)
    assert m.oee.performance == pytest.approx(2 * 1310 / (90 * 60))
    assert m.oee.quality == pytest.approx(1300 / 1310)
    assert m.oee.oee == pytest.approx(1300 * 2 / (100 * 60))             # good x ideal / planned production
    assert m.oee.source == KPI_SOURCE
    (r,) = m.downtime_by_reason
    assert (r.reason_code, r.minutes, r.events) == ("F12", 10, 1)          # planned changeover not a loss
    assert (m.reliability.failures, m.reliability.mtbf_minutes, m.reliability.mttr_minutes) == (1, 90, 10)
    assert rep.line.oee == pytest.approx(m.oee.oee)
    # each period traces to the counter readings, each stop to its signals
    assert rep.counts[0].refs and rep.events[1].refs


def test_per_period_numbers():
    rep = sg.report(TWO_HOURS, [M1], start=t(6), end=t(8))
    first, second = rep.by_period
    assert first.availability == pytest.approx(50 / 60) and first.quality == pytest.approx(700 / 710)
    assert second.availability == pytest.approx(1.0) and second.performance == pytest.approx(0.5)


def test_planned_breaks_from_the_calendar_are_not_losses():
    s = [sig("run_state", t(6), 1), sig("run_state", t(6, 30), 0), sig("run_state", t(6, 45), 1),
         sig("good_count", t(6), 0), sig("good_count", t(7), 900)]
    rep = sg.report(s, [M1], start=t(6), end=t(7), planned=[(t(6, 30), t(6, 45), "Break")])
    i = rep.machines[0].oee.inputs
    assert (i.planned_downtime_minutes, i.unplanned_downtime_minutes, i.run_minutes) == (15, 0, 45)
    assert rep.machines[0].oee.availability == pytest.approx(1.0)


def test_two_machines_and_line_union():
    m2 = sg.MachineConfig(machine_id="M2", line_id="L1", ideal_cycle_seconds=2.0)
    s = TWO_HOURS + [sig("run_state", t(6), 1, "M2"), sig("run_state", t(6, 35), 0, "M2"),
                     sig("run_state", t(6, 50), 1, "M2"), sig("good_count", t(6), 0, "M2"),
                     sig("good_count", t(8), 2000, "M2")]
    rep = sg.report(s, [M1, m2], start=t(6), end=t(8))
    assert [m.machine_id for m in rep.machines] == ["M1", "M2"]
    m2k = rep.machines[1]
    assert m2k.oee.inputs.unplanned_downtime_minutes == 15 and m2k.reliability.failures == 1
    assert m2k.downtime_by_reason[0].reason_text == "No reason given" or m2k.downtime_by_reason[0].reason_code is None


def test_missing_ideal_cycle_warns_and_leaves_performance_unknown():
    m = sg.MachineConfig(machine_id="M1", planned_codes=frozenset({"CO"}))
    rep = sg.report(TWO_HOURS, [m], start=t(6), end=t(8))
    assert rep.machines[0].oee.performance is None and rep.machines[0].oee.availability == pytest.approx(0.9)
    assert any("ideal cycle" in w for w in rep.warnings)


def test_speed_is_averaged_for_information():
    s = [sig("speed", t(6, 1), 100), sig("speed", t(6, 2), 120), sig("speed", t(6, 3), "x")]
    rep = sg.report(s, [M1], start=t(6), end=t(7))
    assert rep.machines[0].avg_speed == pytest.approx(110)


def test_same_inputs_same_answer_in_any_order():
    a = sg.report(TWO_HOURS, [M1], start=t(6), end=t(8))
    b = sg.report(list(reversed(TWO_HOURS)), [M1], start=t(6), end=t(8))
    assert a.model_dump() == b.model_dump()


def test_bad_window():
    with pytest.raises(ValueError):
        sg.report(TWO_HOURS, [M1], start=t(8), end=t(6))


# ---- suggestions --------------------------------------------------------------------------------

def test_suggest_roles_from_names():
    names = ["Line1/Filler3/State", "Line1/Filler3/GoodCount", "Line1/Filler3/RejectCount",
             "Line1/Filler3/FaultCode", "Line1/Filler3/Speed_bpm", "Line1.Capper.Running", "Line1.Capper.Alarm_No",
             "Line1/Ambient/Temp"]
    got = {s.address: s for s in sg.suggest_roles(names, [("m1", "Filler 3"), ("m2", "Capper")])}
    assert {a: (s.role, s.machine_id) for a, s in got.items()} == {
        "Line1/Filler3/State": ("run_state", "m1"), "Line1/Filler3/GoodCount": ("good_count", "m1"),
        "Line1/Filler3/RejectCount": ("reject_count", "m1"), "Line1/Filler3/FaultCode": ("fault_code", "m1"),
        "Line1/Filler3/Speed_bpm": ("speed", "m1"), "Line1.Capper.Running": ("run_state", "m2"),
        "Line1.Capper.Alarm_No": ("fault_code", "m2")}
    assert all(s.why for s in got.values()) and got["Line1/Filler3/State"].confirmed is False


def test_suggest_without_a_machine_match_leaves_machine_empty():
    (s,) = sg.suggest_roles(["PLC1/Good_Parts"], [("m1", "Filler 3")])
    assert s.role == "good_count" and s.machine_id is None


# ---- health ------------------------------------------------------------------------------------

def test_health_stale_gaps_and_drift():
    now = t(8)
    h = sg.assess_health(
        last_seen={"a": t(7, 59), "b": t(7, 40)},
        timestamps={"a": [t(7, 0), t(7, 1), t(7, 20), t(7, 59)]},
        clock_drift_seconds=95, now=now, stale_after=timedelta(minutes=10), gap_after=timedelta(minutes=5))
    assert h.status == "degraded" and h.stale == ["b"]
    assert h.gaps == [sg.Gap(address="a", start=t(7, 1), end=t(7, 20), minutes=19),
                      sg.Gap(address="a", start=t(7, 20), end=t(7, 59), minutes=39)]
    assert h.clock_drift_seconds == 95 and any("clock" in w for w in h.warnings)


def test_health_down_when_nothing_recent():
    h = sg.assess_health(last_seen={"a": t(6)}, timestamps={}, clock_drift_seconds=0, now=t(8))
    assert h.status == "down"
    assert sg.assess_health(last_seen={}, timestamps={}, clock_drift_seconds=None, now=t(8)).status == "down"
    ok = sg.assess_health(last_seen={"a": t(7, 59)}, timestamps={}, clock_drift_seconds=1, now=t(8))
    assert ok.status == "ok" and ok.stale == [] and ok.warnings == []


def test_no_time_before_a_machines_first_reading_counts_as_running():
    """Brief 345: a connection turned on at 6:40 showed the 40 minutes before it as running."""
    machines = [sg.MachineConfig("M1", "L1", ideal_cycle_seconds=2.0)]
    signals = [sig("run_state", t(6, 40), 1), sig("good_count", t(6, 40), 100), sig("run_state", t(6, 50), 0),
               sig("run_state", t(7), 1), sig("good_count", t(7, 10), 400)]
    rep = sg.report(signals, machines, start=t(6), end=t(7, 10))
    (m,) = rep.machines
    assert m.oee.inputs.period_minutes == 30 and m.oee.inputs.unplanned_downtime_minutes == 10
    assert m.oee.availability == pytest.approx(20 / 30)
    assert [(c.start, c.good) for c in rep.counts] == [(t(6, 40), 0), (t(7), 300)]


def test_a_machine_read_before_the_window_keeps_the_whole_window():
    machines = [sg.MachineConfig("M1", "L1")]
    rep = sg.report([sig("run_state", t(5, 55), 1)], machines, start=t(6), end=t(7))
    assert rep.machines[0].oee.inputs.period_minutes == 60
