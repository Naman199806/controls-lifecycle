"""Expected back-up time (brief 152). Synthetic stop histories only; no database, no LLM."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from rules import back_up_time as bt

NOW = datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc)


def stop(n: int, minutes: float | None, *, machine="filler", fault="F004", days_ago: float = 1.0,
         source: bt.Source = "stop_log", fix: str | None = None) -> bt.PastStop:
    return bt.PastStop(ref=f"{source}:{machine}-{fault}-{n}", source=source, machine_id=machine,
                       machine=machine.title(), fault_code=fault, started_at=NOW - timedelta(days=days_ago),
                       minutes=minutes, fixed_by=fix, link=f"/incidents/{n}")


def history(minutes, **kw) -> list[bt.PastStop]:
    return [stop(i, m, days_ago=i + 1, **kw) for i, m in enumerate(minutes)]


def est(stop_log=(), work_orders=(), machine="filler", fault="F004", at=NOW) -> bt.Estimate:
    return bt.estimate(machine_id=machine, fault_code=fault, at=at, stop_log=stop_log, work_order_stops=work_orders)


# ---- the numbers -------------------------------------------------------------------------------------

def test_quantile_is_linear_interpolation_between_closest_ranks():
    xs = [10, 20, 30, 40]
    assert bt.quantile(xs, 0.5) == 25
    assert bt.quantile(xs, 0.25) == 17.5
    assert bt.quantile(xs, 0.75) == 32.5
    assert bt.quantile([7], 0.25) == 7
    assert bt.quantile([40, 10, 30, 20], 0.5) == 25  # order does not matter


def test_median_and_quartiles_on_six_past_stops_and_the_sentence():
    e = est(history([25, 30, 40, 40, 55, 60]))
    assert e.basis == "machine_fault" and e.source == "stop_log"
    assert e.count == 6
    assert e.median_minutes == 40
    assert e.p25_minutes == pytest.approx(32.5)
    assert e.p75_minutes == pytest.approx(51.25)
    assert e.sentence == "Usually running again in about 40 min (6 past stops, 33 to 51 min)."
    assert e.basis_label == "Same machine, same fault"
    assert e.source_label == "From the stop log"
    assert [s.minutes for s in e.used] == [25, 30, 40, 40, 55, 60]  # newest first (history() puts newest first)


def test_long_stops_read_in_hours():
    e = est(history([90, 130, 150]))
    assert e.sentence == "Usually running again in about 2 h 10 min (3 past stops, 1 h 50 min to 2 h 20 min)."
    assert bt.format_minutes(60) == "1 h"
    assert bt.format_minutes(0.4) == "0 min"
    assert bt.format_range(25, 55) == "25 to 55 min"
    assert bt.format_range(50, 80) == "50 min to 1 h 20 min"


def test_only_the_most_recent_20_within_12_months_count():
    old = [stop(100 + i, 500, days_ago=366 + i) for i in range(5)]     # over a year ago: out
    recent = [stop(i, 10 + i, days_ago=i + 1) for i in range(25)]      # 25 recent: keep the newest 20
    e = est(recent + old)
    assert e.count == 20
    assert [s.ref for s in e.used] == [s.ref for s in recent[:20]]
    assert e.median_minutes == pytest.approx(19.5)


def test_open_stops_future_stops_and_the_current_stop_are_left_out():
    hist = history([30, 30, 30])
    still_open = stop(50, None, days_ago=0.5)
    current = stop(51, 5, days_ago=0)                                # starts at the moment asked about
    later = stop(52, 5, days_ago=-1)
    e = est(hist + [still_open, current, later])
    assert e.count == 3 and e.median_minutes == 30


def test_fault_codes_match_ignoring_case_and_spaces():
    e = est(history([20, 30, 40], fault=" f004 "), fault="F004")
    assert e.basis == "machine_fault" and e.count == 3


# ---- outliers: kept and shown ----------------------------------------------------------------------

def test_outliers_are_kept_in_the_numbers_and_marked():
    e = est(history([30, 32, 35, 38, 40, 400]))
    assert e.count == 6
    assert e.median_minutes == pytest.approx(36.5)
    marked = [s for s in e.used if s.outlier]
    assert [s.minutes for s in marked] == [400]
    assert e.outliers == 1
    assert any("far from the rest" in n for n in e.notes)


def test_no_outlier_note_when_none():
    e = est(history([30, 32, 35]))
    assert e.outliers == 0 and not any("far from" in n for n in e.notes)


# ---- fallbacks, labelled ---------------------------------------------------------------------------

def test_fewer_than_three_on_machine_and_fault_falls_back_to_the_fault_on_any_machine():
    hist = history([30, 40]) + [stop(10 + i, m, machine="capper", days_ago=i + 1) for i, m in enumerate([10, 20, 30])]
    e = est(hist)
    assert e.basis == "line_fault" and e.count == 5
    assert e.basis_label == "Same fault on any machine of this line"
    assert e.sentence.startswith("Usually running again in about 30 min (5 past stops")
    assert any("Fewer than 3" in n for n in e.notes)
    assert {t.basis: t.count for t in e.tried if t.source == "stop_log"}["machine_fault"] == 2


def test_then_the_same_machine_any_fault():
    hist = history([30, 40]) + [stop(20 + i, m, fault="E7", days_ago=i + 1) for i, m in enumerate([12, 14, 16])]
    e = est(hist)
    assert e.basis == "machine_any_fault" and e.count == 5
    assert e.basis_label == "Same machine, any fault"


def test_then_not_enough_history_and_never_a_number():
    e = est(history([30, 40]))
    assert e.basis == "none" and e.source is None
    assert e.median_minutes is None and e.p25_minutes is None and e.p75_minutes is None
    assert e.count == 0 and e.used == ()
    assert e.sentence == "Not enough history yet."
    assert [(t.basis, t.source, t.count) for t in e.tried] == [
        ("machine_fault", "stop_log", 2), ("machine_fault", "work_orders", 0),
        ("line_fault", "stop_log", 2), ("line_fault", "work_orders", 0),
        ("machine_any_fault", "stop_log", 2), ("machine_any_fault", "work_orders", 0)]


def test_no_history_at_all():
    e = est()
    assert e.basis == "none" and e.sentence == "Not enough history yet." and e.median_minutes is None


def test_no_fault_code_skips_the_fault_tiers():
    e = est(history([20, 30, 40]), fault=None)
    assert e.basis == "machine_any_fault"
    assert [(t.basis, t.source) for t in e.tried] == [("machine_any_fault", "stop_log")]  # found: stops there


def test_no_machine_uses_the_fault_on_the_line_only():
    e = est(history([20, 30, 40]), machine=None)
    assert e.basis == "line_fault"


# ---- stop log, else the stops found in work orders ---------------------------------------------------

def test_stop_log_first_then_work_orders_never_mixed():
    log = history([30, 40])                                   # 2: not enough
    wos = history([50, 60, 70], source="work_orders")
    e = est(log, wos)
    assert e.basis == "machine_fault" and e.source == "work_orders" and e.count == 3
    assert e.source_label == "From stops found in work orders"
    assert all(s.source == "work_orders" for s in e.used)
    assert e.median_minutes == 60


def test_stop_log_wins_when_it_has_enough():
    e = est(history([30, 30, 30]), history([90, 90, 90], source="work_orders"))
    assert e.source == "stop_log" and e.median_minutes == 30


# ---- turning records into past stops --------------------------------------------------------------

def test_work_order_stop_times_like_brief_149():
    opened = NOW - timedelta(days=3)
    s = bt.work_order_stop(id="w1", machine_id="filler", machine="Filler", opened_at=opened,
                           closed_at=opened + timedelta(minutes=50), downtime_minutes=35, wo_type="corrective",
                           failure_code="F004", description="Reset drive", link="/x")
    assert s is not None and s.minutes == 35 and s.timing == "downtime field on the work order"
    assert s.ref == "work_order:w1" and s.source == "work_orders" and s.fixed_by == "Reset drive"
    s = bt.work_order_stop(id="w2", machine_id="filler", machine="Filler", opened_at=opened,
                           closed_at=opened + timedelta(hours=20), downtime_minutes=0, wo_type="corrective",
                           failure_code=None, description=None, link=None)
    assert s is not None and s.minutes == 480 and "capped" in s.timing
    s = bt.work_order_stop(id="w3", machine_id="filler", machine="Filler", opened_at=opened, closed_at=None,
                           downtime_minutes=None, wo_type="corrective", failure_code=None, description=None,
                           link=None)
    assert s is not None and s.minutes is None
    for kind in ("preventive", "inspection"):
        assert bt.work_order_stop(id="p", machine_id="filler", machine="Filler", opened_at=opened,
                                  closed_at=opened + timedelta(minutes=5), downtime_minutes=None, wo_type=kind,
                                  failure_code="F004", description=None, link=None) is None
    other_with_code = bt.work_order_stop(id="o", machine_id="filler", machine="Filler", opened_at=opened,
                                         closed_at=opened + timedelta(minutes=5), downtime_minutes=None,
                                         wo_type="other", failure_code="F004", description=None, link=None)
    assert other_with_code is not None and other_with_code.minutes == 5


def test_stop_log_stop_minutes_from_start_and_end():
    a = NOW - timedelta(days=2)
    s = bt.stop_log_stop(id="d1", machine_id="filler", machine="Filler", started_at=a,
                         ended_at=a + timedelta(minutes=42, seconds=30), fault_code="F004", fixed_by=None, link="/l")
    assert s.minutes == 42.5 and s.ref == "downtime_event:d1" and s.timing == "stop log start to end"
    still = bt.stop_log_stop(id="d2", machine_id="filler", machine="Filler", started_at=a, ended_at=None,
                             fault_code="F004", fixed_by=None, link=None)
    assert still.minutes is None


def test_method_names_the_rule_and_its_version():
    e = est(history([30, 30, 30]))
    assert e.rule == "rules.back_up_time" and e.method_version == bt.METHOD_VERSION
    assert "median" in e.method and "25th" in e.method and "12 months" in e.method
