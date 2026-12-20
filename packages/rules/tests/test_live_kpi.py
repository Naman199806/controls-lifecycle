"""Brief 284: live OEE, act-now card and count reconciliation. Synthetic data only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from rules.fault_match import FixRecord
from rules.kpi import Period, Stop, oee
from rules.live_kpi import (ActThresholds, MachineLive, StateSpan, act_now, check_thresholds, live_line_oee,
                            live_machine_oee, reconcile_counts, usual_fix_minutes)

UTC = timezone.utc
START = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
END = START + timedelta(hours=8)


def at(minutes):
    return START + timedelta(minutes=minutes)


def span(machine, state, m0, m1, **kw):
    return StateSpan(machine_id=machine, state=state, start=at(m0), end=None if m1 is None else at(m1), **kw)


def machines():
    return [
        MachineLive("M1", good=3000, scrap=100, ideal_cycle_seconds=3.0, spans=(
            span("M1", "running", 0, 100), span("M1", "stopped", 100, 130, reason_code="JAM"),
            span("M1", "running", 130, 200), span("M1", "starved", 200, 210), span("M1", "running", 210, 480))),
        MachineLive("M2", good=2900, scrap=80, ideal_cycle_seconds=3.0, spans=(
            span("M2", "running", 0, 60), span("M2", "blocked", 60, 75), span("M2", "running", 75, 300),
            span("M2", "stopped", 300, 310, planned=True, reason_code="CLEAN"), span("M2", "running", 310, 480))),
    ]


def daily(ms, line_good, line_scrap, line_ideal=3.0):
    """The same inputs through the daily path: a Period and Stops, then kpi.oee."""
    stops = []
    for m in ms:
        for s in m.spans:
            if s.state != "running":
                stops.append(Stop(line_id="L1", machine_id=m.machine_id, start=s.start, end=s.end, planned=s.planned,
                                  reason_code=s.reason_code, reason_text=None))
    p = Period(line_id="L1", machine_id=None, shift="A", start=START, end=END, good=line_good, scrap=line_scrap,
               ideal_cycle_seconds=line_ideal)
    return oee([p], stops, "L1")


def test_live_equals_end_of_shift_once_closed():
    ms = machines()
    live = live_line_oee("L1", ms, shift_start=START, shift_end=END, as_of=END + timedelta(minutes=3),
                         good=2900, scrap=80, ideal_cycle_seconds=3.0)
    ref = daily(ms, 2900, 80)
    assert live.closed is True
    assert live.oee.model_dump() == ref.model_dump()


def test_live_machine_equals_daily_machine_when_closed():
    m = machines()[0]
    live = live_machine_oee("L1", m, shift_start=START, shift_end=END, as_of=END)
    stops = [Stop(line_id="L1", machine_id="M1", start=s.start, end=s.end, planned=False, reason_code=s.reason_code,
                  reason_text=None) for s in m.spans if s.state != "running"]
    p = Period(line_id="L1", machine_id="M1", shift="A", start=START, end=END, good=3000, scrap=100,
               ideal_cycle_seconds=3.0)
    assert live.oee.model_dump() == oee([p], stops, "M1").model_dump()


def test_mid_shift_window_ends_at_as_of_and_is_open():
    ms = machines()
    live = live_line_oee("L1", ms, shift_start=START, shift_end=END, as_of=at(240), good=1500, scrap=40,
                         ideal_cycle_seconds=3.0)
    assert live.closed is False
    assert live.oee.inputs.period_minutes == 240
    # M1 stopped 30 + starved 10, M2 blocked 15 + planned 0 so far; union of unplanned = 55 min
    assert live.oee.inputs.unplanned_downtime_minutes == 55


def test_open_stop_runs_to_as_of():
    m = MachineLive("M1", good=10, scrap=0, ideal_cycle_seconds=3.0,
                    spans=(span("M1", "running", 0, 100), span("M1", "stopped", 100, None)))
    live = live_machine_oee("L1", m, shift_start=START, shift_end=END, as_of=at(130))
    assert live.oee.inputs.unplanned_downtime_minutes == 30
    assert live.oee.availability == pytest.approx(100 / 130)


def test_planned_state_is_excluded_not_a_loss():
    m = machines()[1]
    live = live_machine_oee("L1", m, shift_start=START, shift_end=END, as_of=END)
    assert live.oee.inputs.planned_downtime_minutes == 10


def test_before_shift_start_and_no_counts_give_none_not_zero():
    live = live_line_oee("L1", machines(), shift_start=START, shift_end=END, as_of=START, good=0, scrap=0,
                         ideal_cycle_seconds=3.0)
    assert live.oee.oee is None


def test_spans_outside_window_are_clipped():
    m = MachineLive("M1", good=5, scrap=0, ideal_cycle_seconds=3.0,
                    spans=(span("M1", "stopped", -60, 30), span("M1", "running", 30, 120)))
    live = live_machine_oee("L1", m, shift_start=START, shift_end=END, as_of=at(120))
    assert live.oee.inputs.unplanned_downtime_minutes == 30


def test_same_inputs_same_answer():
    a = live_line_oee("L1", machines(), shift_start=START, shift_end=END, as_of=at(200), good=1, scrap=0, ideal_cycle_seconds=3)
    b = live_line_oee("L1", list(reversed(machines())), shift_start=START, shift_end=END, as_of=at(200), good=1,
                      scrap=0, ideal_cycle_seconds=3)
    assert a.oee.model_dump() == b.oee.model_dump()


# ---- act now -----------------------------------------------------------------------------------------------------

def fix(i, minutes, code="SRVO-062", machine="M1", days_ago=3, by="Priya"):
    return FixRecord(id=f"f{i}", ticket_id=f"t{i}", machine_id=machine, model="X1", fault_code=code, alarm_text=None,
                     cause="Worn encoder cable", fix_text="Replaced encoder cable", parts=("CAB-1",), minutes=minutes,
                     fixed_by=by, fixed_at=END - timedelta(days=days_ago), href=f"/tickets/t{i}")


def test_usual_fix_is_median_and_needs_three_fixes():
    assert usual_fix_minutes([10, 20]) is None
    assert usual_fix_minutes([10, 20, 60]) == 20
    assert usual_fix_minutes([10, None, 30, 20, 0]) == 20     # unknown and zero minutes are ignored


def stopped_machine(minutes_ago):
    return MachineLive("M1", good=10, scrap=0, ideal_cycle_seconds=3.0, name="Filler", fault_code="SRVO-062",
                       spans=(span("M1", "running", 0, 100), span("M1", "stopped", 100, None, reason_code="SRVO-062")))


NOW = at(100 + 45)
CREW = ("Priya N", "Sam K")


def test_card_when_stopped_longer_than_usual_fix():
    fixes = [fix(1, 10), fix(2, 15), fix(3, 20)]
    card = act_now("L1", [stopped_machine(45)], as_of=NOW, thresholds=ActThresholds(), fixes=fixes, on_shift=CREW,
                   plan_expected=0, plan_actual=0)
    assert card is not None
    assert card.kind == "machine_stopped" and card.machine_id == "M1"
    assert card.stopped_minutes == 45 and card.usual_minutes == 15
    assert card.last_fix.href == "/tickets/t1" or card.last_fix.href == "/tickets/t3"
    assert card.last_fix.what == "Replaced encoder cable"
    assert card.on_shift == CREW
    assert card.ticket["machine_id"] == "M1" and card.ticket["fault_code"] == "SRVO-062"
    assert "15" in card.why and "45" in card.why


def test_last_fix_is_the_newest_match():
    fixes = [fix(1, 10, days_ago=9), fix(2, 15, days_ago=1), fix(3, 20, days_ago=5)]
    card = act_now("L1", [stopped_machine(45)], as_of=NOW, thresholds=ActThresholds(), fixes=fixes, on_shift=(),
                   plan_expected=0, plan_actual=0)
    assert card.last_fix.href == "/tickets/t2"
    assert card.last_fix.minutes == 15


def test_no_card_inside_usual_fix_time():
    fixes = [fix(1, 60), fix(2, 70), fix(3, 80)]
    assert act_now("L1", [stopped_machine(45)], as_of=NOW, thresholds=ActThresholds(), fixes=fixes, on_shift=CREW,
                   plan_expected=0, plan_actual=0) is None


def test_without_history_the_line_default_applies():
    t = ActThresholds(default_stop_minutes=30)
    card = act_now("L1", [stopped_machine(45)], as_of=NOW, thresholds=t, fixes=[], on_shift=(),
                   plan_expected=0, plan_actual=0)
    assert card.usual_minutes == 30 and card.last_fix is None
    t2 = ActThresholds(default_stop_minutes=60)
    assert act_now("L1", [stopped_machine(45)], as_of=NOW, thresholds=t2, fixes=[], on_shift=(),
                   plan_expected=0, plan_actual=0) is None


def test_behind_plan_card_when_nothing_stopped():
    running = MachineLive("M1", good=10, scrap=0, ideal_cycle_seconds=3.0, name="Filler",
                          spans=(span("M1", "running", 0, None),))
    card = act_now("L1", [running], as_of=NOW, thresholds=ActThresholds(behind_plan_pct=10), fixes=[], on_shift=CREW,
                   plan_expected=1000, plan_actual=850)
    assert card.kind == "line_behind" and card.behind_pct == 15
    assert act_now("L1", [running], as_of=NOW, thresholds=ActThresholds(behind_plan_pct=20), fixes=[], on_shift=CREW,
                   plan_expected=1000, plan_actual=850) is None


def test_one_card_the_stop_wins_over_behind_plan():
    card = act_now("L1", [stopped_machine(45)], as_of=NOW, thresholds=ActThresholds(), fixes=[], on_shift=(),
                   plan_expected=1000, plan_actual=100)
    assert card.kind == "machine_stopped"


def test_worst_overrun_machine_is_the_card():
    a = stopped_machine(45)
    b = MachineLive("M2", good=1, scrap=0, ideal_cycle_seconds=3.0, name="Capper", fault_code=None,
                    spans=(span("M2", "stopped", 105, None),))
    card = act_now("L1", [a, b], as_of=NOW, thresholds=ActThresholds(default_stop_minutes=10), fixes=[], on_shift=(),
                   plan_expected=0, plan_actual=0)
    assert card.machine_id == "M1"       # overrun ratio 45/10 beats 40/10


def test_planned_stop_never_raises_a_card():
    m = MachineLive("M1", good=1, scrap=0, ideal_cycle_seconds=3.0, name="Filler",
                    spans=(span("M1", "stopped", 100, None, planned=True),))
    assert act_now("L1", [m], as_of=NOW, thresholds=ActThresholds(default_stop_minutes=1), fixes=[], on_shift=(),
                   plan_expected=0, plan_actual=0) is None


def test_thresholds_are_validated():
    assert check_thresholds(ActThresholds()) == []
    assert check_thresholds(ActThresholds(default_stop_minutes=0))
    assert check_thresholds(ActThresholds(behind_plan_pct=0))
    assert check_thresholds(ActThresholds(behind_plan_pct=101))
    assert check_thresholds(ActThresholds(min_history=1))


# ---- reconciliation ----------------------------------------------------------------------------------------------

def test_reconcile_within_one_percent_is_fine():
    r = reconcile_counts(live_count=1000, plc_count=1005)
    assert r.ok and r.difference == -5 and r.difference_pct == pytest.approx(0.4975, abs=1e-3)
    assert r.health_item is None


def test_reconcile_over_one_percent_raises_a_data_health_item():
    r = reconcile_counts(live_count=980, plc_count=1000, machine="Filler", day="2026-12-01")
    assert not r.ok and r.health_item
    assert r.health_item["severity"] == "warning" and "Filler" in r.health_item["title"]
    assert "2.0%" in r.health_item["detail"]


def test_reconcile_exactly_one_percent_passes_and_no_counter_is_not_checked():
    assert reconcile_counts(live_count=990, plc_count=1000).ok
    r = reconcile_counts(live_count=990, plc_count=None)
    assert r.checked is False and r.health_item is None


def test_reconcile_zero_plc_count():
    assert reconcile_counts(live_count=0, plc_count=0).ok
    assert not reconcile_counts(live_count=5, plc_count=0).ok


def test_no_write_calls_in_module():
    import rules.live_kpi as mod, inspect, re
    src = inspect.getsource(mod)
    assert not re.search(r"\.(write|set_tag|acknowledge|download|put|post)\(", src)


def test_live_numbers_payload_is_json_and_agrees_with_the_parts():
    import json
    ms = machines()
    n = live_numbers_for(ms, at(240))
    json.dumps(n)
    ref = live_line_oee("L1", ms, shift_start=START, shift_end=END, as_of=at(240), good=1500, scrap=40,
                        ideal_cycle_seconds=3.0)
    assert n["oee"]["oee"] == ref.oee.oee and n["closed"] is False
    assert {m["id"] for m in n["machines"]} == {"M1", "M2"}
    assert n["plan"]["expected_now"] == 1000.0       # 2000 planned, 240 of 480 min done
    assert n["reconciliation"]["checked"] is False


def test_closed_shift_payload_has_no_card_and_checks_the_plc_count():
    n = live_numbers_for(machines(), END + timedelta(minutes=1), plc_count=1000)
    assert n["closed"] is True and n["act_now"] is None
    assert n["reconciliation"]["checked"] and n["reconciliation"]["health_item"]


def live_numbers_for(ms, as_of, plc_count=None):
    from rules.live_kpi import live_numbers
    return live_numbers("L1", "Line 1", ms, shift_start=START, shift_end=END, as_of=as_of, good=1500, scrap=40,
                        ideal_cycle_seconds=3.0, thresholds=ActThresholds(), fixes=[], on_shift=("Priya N",),
                        plan_total=2000, plc_count=plc_count)
