"""Shift windows from a line calendar, SQDC roll-ups and red/green rules (brief 93). Synthetic data only."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

import pytest

from rules import shift
from rules.kpi import Period, Stop

UTC = timezone.utc


def t(h, m=0, d=8):
    return datetime(2026, 12, d, h, m, tzinfo=UTC)


CAL = shift.Calendar(tz="UTC", shifts=(
    shift.ShiftDef(name="Early", start=time(6), end=time(14)),
    shift.ShiftDef(name="Late", start=time(14), end=time(22)),
    shift.ShiftDef(name="Night", start=time(22), end=time(6)),
), planned_output=4000)


# ---- calendar -----------------------------------------------------------------------------

def test_calendar_validation_rejects_overlaps_bad_lengths_and_zones():
    shift.validate_calendar(CAL)
    with pytest.raises(shift.ShiftCalendarError, match="overlap"):
        shift.validate_calendar(shift.Calendar(tz="UTC", shifts=(
            shift.ShiftDef("A", time(6), time(15)), shift.ShiftDef("B", time(14), time(22)))))
    with pytest.raises(shift.ShiftCalendarError, match="length"):
        shift.validate_calendar(shift.Calendar(tz="UTC", shifts=(shift.ShiftDef("A", time(6), time(6)),)))
    with pytest.raises(shift.ShiftCalendarError, match="time zone"):
        shift.validate_calendar(shift.Calendar(tz="Mars/Olympus", shifts=CAL.shifts))
    with pytest.raises(shift.ShiftCalendarError, match="name"):
        shift.validate_calendar(shift.Calendar(tz="UTC", shifts=(
            shift.ShiftDef("A", time(6), time(14)), shift.ShiftDef("A", time(14), time(22)))))
    with pytest.raises(shift.ShiftCalendarError, match="at least one"):
        shift.validate_calendar(shift.Calendar(tz="UTC", shifts=()))
    with pytest.raises(shift.ShiftCalendarError, match="planned"):
        shift.validate_calendar(shift.Calendar(tz="UTC", shifts=CAL.shifts, planned_output=-1))


def test_windows_cross_midnight_and_carry_the_local_production_day():
    ws = shift.shift_windows(CAL, t(0), t(0, d=9))
    assert [(w.name, w.start, w.end) for w in ws] == [
        ("Night", t(22, d=7), t(6)), ("Early", t(6), t(14)), ("Late", t(14), t(22)), ("Night", t(22), t(6, d=9))]
    assert ws[0].day == date(2026, 12, 7) and ws[-1].day == date(2026, 12, 8)
    assert ws[1].key == "2026-12-08 Early" and ws[1].hours == 8


def test_current_and_last_ended_shift():
    assert shift.shift_at(CAL, t(13, 59)).name == "Early"
    assert shift.shift_at(CAL, t(14)).name == "Late"
    assert shift.shift_at(CAL, t(3)).start == t(22, d=7)
    last = shift.last_ended(CAL, t(15))
    assert (last.name, last.end) == ("Early", t(14))
    gap = shift.Calendar(tz="UTC", shifts=(shift.ShiftDef("Day", time(7), time(15)),))
    assert shift.shift_at(gap, t(20)) is None
    assert shift.last_ended(gap, t(20)).end == t(15)
    assert shift.last_ended(gap, t(6)).end == t(15, d=7)


def test_local_time_zone_with_daylight_saving():
    pytest.importorskip("tzdata") if not _has_zone("America/Chicago") else None
    cal = shift.Calendar(tz="America/Chicago", shifts=(shift.ShiftDef("Day", time(6), time(14)),))
    summer = shift.shift_windows(cal, datetime(2026, 7, 1, tzinfo=UTC), datetime(2026, 7, 2, tzinfo=UTC))[0]
    winter = shift.shift_windows(cal, datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 2, tzinfo=UTC))[0]
    assert summer.start.hour == 11 and winter.start.hour == 12      # 06:00 local = 11:00 / 12:00 UTC
    assert summer.start.tzinfo == UTC


def _has_zone(name):
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(name)
        return True
    except Exception:  # noqa: BLE001
        return False


# ---- SQDC roll-up -------------------------------------------------------------------------

def runs(good=3600, scrap=40, start=t(6), end=t(14)):
    return [Period(line_id="L1", machine_id=None, shift="Early", start=start, end=end, good=good, scrap=scrap,
                   ideal_cycle_seconds=6.0, ref="mes.csv row 2")]


def stops():
    return [Stop("L1", "M1", t(7), t(7, 30), False, "JAM", "Bottle jam", "dt.csv row 2"),
            Stop("L1", "M1", t(9), t(9, 10), False, "JAM", "Bottle jam", "dt.csv row 3"),
            Stop("L1", "M2", t(10), t(10, 20), False, "LBL", "Label web break", "dt.csv row 4"),
            Stop("L1", None, t(12), t(12, 30), True, "BRK", "Break", "dt.csv row 5")]


def test_rollup_counts_output_scrap_downtime_and_oee():
    r = shift.rollup(runs(), stops(), start=t(6), end=t(14), planned_output=4000, safety_events=0,
                     safety_reported=True, spec_flags=1, spc_flags=2)
    assert (r.good, r.scrap, r.planned_output) == (3600, 40, 4000)
    assert r.attainment == pytest.approx(0.9)
    assert r.scrap_rate == pytest.approx(40 / 3640)
    assert r.unplanned_minutes == pytest.approx(60.0) and r.planned_minutes == pytest.approx(30.0)
    assert r.oee is not None and 0 < r.oee < 1
    assert (r.safety_events, r.spec_flags, r.spc_flags) == (0, 1, 2)


def test_tiles_red_green_and_no_data_from_fixed_thresholds():
    th = shift.Thresholds(max_safety_events=0, max_scrap_rate=0.01, max_spec_flags=0, min_attainment=0.95,
                          max_unplanned_minutes=45)
    r = shift.rollup(runs(), stops(), start=t(6), end=t(14), planned_output=4000, safety_events=0,
                     safety_reported=True, spec_flags=1, spc_flags=0)
    tiles = {x.key: x for x in shift.sqdc_tiles(r, th)}
    assert list(tiles) == ["safety", "quality", "delivery", "cost"]
    assert tiles["safety"].status == "green" and tiles["safety"].value == 0
    q = tiles["quality"]
    assert q.status == "red" and "scrap" in q.reasons[0] and "out of spec" in q.reasons[1]
    assert tiles["delivery"].status == "red" and tiles["delivery"].value == pytest.approx(0.9)
    assert "90.0%" in tiles["delivery"].reasons[0] and "95.0%" in tiles["delivery"].reasons[0]
    assert tiles["cost"].status == "red" and "60 min" in tiles["cost"].reasons[0]
    assert all(x.rule and x.source for x in tiles.values())
    good = shift.rollup(runs(good=3990, scrap=1), stops()[:1], start=t(6), end=t(14), planned_output=4000,
                        safety_events=0, safety_reported=True, spec_flags=0, spc_flags=0)
    assert {x.key: x.status for x in shift.sqdc_tiles(good, th)} == {
        "safety": "green", "quality": "green", "delivery": "green", "cost": "green"}
    empty = shift.rollup([], [], start=t(6), end=t(14), planned_output=None, safety_events=0,
                         safety_reported=False, spec_flags=0, spc_flags=0)
    assert {x.key: x.status for x in shift.sqdc_tiles(empty, th)} == {
        "safety": "no_data", "quality": "no_data", "delivery": "no_data", "cost": "no_data"}
    hurt = shift.rollup([], [], start=t(6), end=t(14), planned_output=None, safety_events=1,
                        safety_reported=True, spec_flags=0, spc_flags=0)
    assert shift.sqdc_tiles(hurt, th)[0].status == "red"


def test_thresholds_validate():
    shift.validate_thresholds(shift.Thresholds())
    with pytest.raises(shift.ShiftCalendarError):
        shift.validate_thresholds(shift.Thresholds(max_scrap_rate=1.5))
    with pytest.raises(shift.ShiftCalendarError):
        shift.validate_thresholds(shift.Thresholds(min_attainment=-0.1))
    with pytest.raises(shift.ShiftCalendarError):
        shift.validate_thresholds(shift.Thresholds(max_unplanned_minutes=-1))


def test_plan_scales_with_partial_windows():
    # a 24 h window holds three 8 h shifts of planned output
    assert shift.planned_for(CAL, t(0), t(0, d=9)) == 12000
    w = shift.shift_windows(CAL, t(6), t(14))
    assert shift.planned_for(CAL, t(6), t(14)) == 4000 and len(w) == 1
    assert shift.planned_for(CAL, t(6), t(10)) == 2000
    assert shift.planned_for(shift.Calendar(tz="UTC", shifts=CAL.shifts), t(6), t(14)) is None


def test_top_problems_are_the_biggest_unplanned_losses():
    top = shift.top_problems(stops(), start=t(6), end=t(14), n=3)
    assert [p.key for p in top] == ["M1|JAM", "M2|LBL"]
    assert top[0].minutes == pytest.approx(40.0) and top[0].events == 2
    assert top[0].machine_id == "M1" and top[0].reason_text == "Bottle jam"


# ---- actions ------------------------------------------------------------------------------

def test_action_state_overdue_after_due_day():
    today = date(2026, 12, 8)
    assert shift.action_state("open", date(2026, 12, 7), today) == "overdue"
    assert shift.action_state("open", today, today) == "open"
    assert shift.action_state("open", None, today) == "open"
    assert shift.action_state("done", date(2026, 12, 1), today) == "done"
    assert shift.action_state("cancelled", date(2026, 12, 1), today) == "cancelled"


def test_trend_is_one_tile_set_per_day():
    th = shift.Thresholds(max_unplanned_minutes=15)       # per shift: 45 min for a day of three shifts
    days = shift.daily_trend(CAL, runs(), stops(), th, end=t(0, d=9), days=7, safety_by_day={date(2026, 12, 8): 0})
    assert len(days) == 7 and days[-1].day == date(2026, 12, 8)
    assert days[-1].statuses["cost"] == "red" and days[0].statuses["cost"] == "no_data"
    assert days[0].statuses["delivery"] == "no_data" and days[-1].statuses["safety"] == "green"
    assert days[0].statuses["safety"] == "no_data"


def test_window_bounds_are_checked():
    with pytest.raises(ValueError):
        shift.rollup([], [], start=t(14), end=t(6), planned_output=None, safety_events=0, safety_reported=False,
                     spec_flags=0, spc_flags=0)
    with pytest.raises(ValueError):
        shift.shift_windows(CAL, t(6), t(6) + timedelta(days=40))
