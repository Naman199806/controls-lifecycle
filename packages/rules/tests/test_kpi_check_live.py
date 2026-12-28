"""Our live number next to the plant's (brief 369): each cause alone, two together, one hidden behind another of
opposite sign, a missing shift, limits, and a clock change night. Synthetic data only."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

import pytest

from rules.kpi_check import (
    CmpStop, CountRow, OurShift, ShiftInput, TheirMethod, TheirShift, compare_shift, summarize_shifts,
)
from rules.shift import Calendar, ShiftDef, shift_windows

T0 = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)
END = T0 + timedelta(hours=8)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def stop(a: float, b: float, planned: bool = False, reason: str = "Jam") -> CmpStop:
    return CmpStop(start=at(a), end=at(b), planned=planned, reason=reason)


def ours(stops=(), good=800, rejects=20, cycle=30.0, unread=(), present=True) -> OurShift:
    return OurShift(present=present, good=good, rejects=rejects, ideal_cycle_seconds=cycle, stops=tuple(stops),
                    unread=tuple(unread), source="live connection Line 4 PLC")


def theirs(log=None, window=(T0, END), rows=(), cycle=None, **values) -> TheirShift:
    values = {"good": 800.0, "rejects": 20.0, **values}
    return TheirShift(values=values, sources={k: "export: counts.csv row 2" for k in values}, window=window,
                      stops=None if log is None else tuple(log), ideal_cycle_seconds=cycle, rows=tuple(rows))


def run(our, their, *, method=TheirMethod(), limits=None, recount=None, start=T0, end=END):
    return compare_shift(ShiftInput(key=start.isoformat(), label="A", start=start, end=end, ours=our, theirs=their,
                                    ours_in_their_window=recount), method=method, limits=limits or {})


def row(result, metric):
    return next(m for m in result.metrics if m.metric == metric)


def parts(result, metric):
    return {p.cause: p.amount for p in row(result, metric).parts}


def check_identity(result):
    for m in result.metrics:
        if m.difference is not None:
            assert sum(p.amount for p in m.parts) + m.not_explained == pytest.approx(m.difference, abs=1e-6), m.metric


def test_same_data_has_no_parts_and_nothing_unexplained():
    s = [stop(60, 90)]
    r = run(ours(s), theirs(s, downtime_minutes=30, stops=1))
    assert row(r, "downtime_minutes").difference == 0 and row(r, "downtime_minutes").parts == []
    assert row(r, "downtime_minutes").not_explained == 0 and row(r, "stops").difference == 0
    assert row(r, "good").theirs == 800 and row(r, "good").ours == 800
    assert row(r, "downtime_minutes").theirs_source.startswith("export")
    assert row(r, "downtime_minutes").ours_source == "live connection Line 4 PLC"


def test_time_not_read_alone():
    """Their stop and parts fall where the live connection could not read."""
    their_rows = [CountRow(start=at(0), end=at(60), good=100, rejects=2),
                  CountRow(start=at(60), end=at(120), good=100, rejects=2)]
    r = run(ours([], good=700, rejects=18, unread=[(at(60), at(120))]),
            theirs([stop(70, 90)], rows=their_rows, downtime_minutes=20, stops=1))
    assert parts(r, "downtime_minutes") == {"time_not_read": -20}
    assert parts(r, "stops") == {"time_not_read": -1}
    assert parts(r, "good") == {"time_not_read": -100} and parts(r, "rejects") == {"time_not_read": -2}
    assert row(r, "good").not_explained == 0 and row(r, "downtime_minutes").not_explained == 0
    assert r.unread_minutes == 60
    check_identity(r)


def test_planned_stops_counted_differently_alone():
    s = stop(60, 90, planned=True, reason="Changeover")
    r = run(ours([s]), theirs([stop(60, 90)], downtime_minutes=30, stops=1))
    assert parts(r, "downtime_minutes") == {"planned": -30} and parts(r, "stops") == {"planned": -1}
    assert row(r, "downtime_minutes").not_explained == 0
    check_identity(r)


def test_planned_counted_as_downtime_by_their_stated_method_with_typed_numbers():
    r = run(ours([stop(0, 15, planned=True)]), theirs(None, downtime_minutes=15),
            method=TheirMethod(planned_counted_as_downtime=True))
    assert parts(r, "downtime_minutes") == {"planned": -15} and row(r, "downtime_minutes").not_explained == 0


def test_short_stops_they_leave_out_alone():
    s = [stop(10, 12), stop(60, 90), stop(120, 123)]
    r = run(ours(s), theirs([stop(60, 90)], downtime_minutes=30, stops=1), method=TheirMethod(short_stop_minutes=5))
    assert parts(r, "downtime_minutes") == {"short_stops": 5} and parts(r, "stops") == {"short_stops": 2}
    assert row(r, "downtime_minutes").not_explained == 0
    check_identity(r)


def test_without_a_stated_threshold_a_short_stop_is_a_stop_only_we_have():
    r = run(ours([stop(10, 12)]), theirs([], downtime_minutes=0, stops=0))
    assert parts(r, "downtime_minutes") == {"only_ours": 2}


def test_another_shift_start_alone():
    """Their shift starts 30 minutes later: our stop before it and our first parts are not theirs."""
    r = run(ours([stop(5, 25)]), theirs([], window=(at(30), at(510)), good=760, rejects=19, downtime_minutes=0, stops=0),
            recount=(760, 19))
    assert parts(r, "downtime_minutes") == {"shift_start": 20} and parts(r, "stops") == {"shift_start": 1}
    assert parts(r, "good") == {"shift_start": 40} and parts(r, "rejects") == {"shift_start": 1}
    assert row(r, "good").not_explained == 0 and r.their_start == at(30)
    check_identity(r)


def test_another_shift_start_without_a_recount_leaves_the_parts_unexplained():
    r = run(ours([]), theirs([], window=(at(30), at(510)), good=760, downtime_minutes=0), recount=None)
    assert parts(r, "good") == {} and row(r, "good").not_explained == 40


def test_another_ideal_cycle_time_alone():
    r = run(ours([], good=800, rejects=0, cycle=30.0), theirs([], cycle=27.0, rejects=0, oee=75.0))
    oee = row(r, "oee")
    assert oee.ours == pytest.approx(83.333333) and oee.theirs == 75.0
    assert parts(r, "oee") == {"ideal_cycle": pytest.approx(8.333333)}
    assert oee.not_explained == pytest.approx(0, abs=1e-6)
    assert next(p for p in oee.parts if p.cause == "ideal_cycle").minutes == pytest.approx(40)   # 800 x 3 s
    check_identity(r)


def test_a_stop_only_one_side_has():
    r = run(ours([stop(60, 90), stop(200, 210)]), theirs([stop(60, 90), stop(300, 345)], downtime_minutes=75, stops=2))
    assert parts(r, "downtime_minutes") == {"only_ours": 10, "only_theirs": -45}
    assert parts(r, "stops") == {"only_ours": 1, "only_theirs": -1}
    assert row(r, "downtime_minutes").not_explained == 0
    listed = [(p.ours and p.ours.start, p.theirs and p.theirs.start) for p in r.unexplained_stops]
    assert listed == [(None, at(300)), (at(200), None)]                # largest first, side by side with times
    check_identity(r)


def test_two_causes_together():
    r = run(ours([stop(10, 12), stop(60, 90, planned=True)]), theirs([stop(60, 90)], downtime_minutes=30, stops=1),
            method=TheirMethod(short_stop_minutes=5))
    assert parts(r, "downtime_minutes") == {"planned": -30, "short_stops": 2}
    assert row(r, "downtime_minutes").difference == -28 and row(r, "downtime_minutes").not_explained == 0
    check_identity(r)


def test_one_cause_hidden_behind_another_of_opposite_sign_is_still_shown():
    """We have a 20 minute stop they do not, they have 20 minutes of planned time we count as planned: the totals
    agree and the stops do not."""
    r = run(ours([stop(30, 50), stop(100, 120, planned=True)]),
            theirs([stop(100, 120)], downtime_minutes=20, stops=1), limits={"downtime_minutes": 5})
    m = row(r, "downtime_minutes")
    assert m.difference == 0 and m.inside is True and m.parts_cancel is True
    assert parts(r, "downtime_minutes") == {"planned": -20, "only_ours": 20}
    assert [p.ours.start for p in r.unexplained_stops] == [at(30)]
    check_identity(r)


def test_what_no_rule_explains_is_shown_with_its_size_and_not_spread():
    """The same stop, 10 minutes longer in their log, and 12 parts nothing accounts for."""
    r = run(ours([stop(60, 80)], good=788), theirs([stop(60, 90)], downtime_minutes=30, stops=1))
    assert row(r, "downtime_minutes").parts == [] and row(r, "downtime_minutes").not_explained == -10
    assert row(r, "good").parts == [] and row(r, "good").not_explained == -12
    assert [(p.minutes, p.ours.start, p.theirs.start) for p in r.unexplained_stops] == [(-10, at(60), at(60))]


def test_a_live_number_is_never_filled_from_the_export():
    r = run(ours(present=False, good=None, rejects=None), theirs([stop(1, 9)], downtime_minutes=8, stops=1))
    assert all(m.ours is None and m.difference is None for m in r.metrics)
    assert r.status == "not_compared" and r.not_compared_reason == "no_live_data"
    assert row(r, "good").theirs == 800


def test_a_shift_without_their_number_is_not_compared_never_agreeing():
    r = run(ours([stop(60, 90)]), None, limits={"good": 10})
    assert r.status == "not_compared" and r.not_compared_reason == "no_plant_number"
    assert row(r, "good").ours == 800 and row(r, "good").theirs is None and row(r, "good").inside is None


def test_limits_give_the_verdict_and_no_limits_give_none():
    same = theirs([], downtime_minutes=0, stops=0, good=795)
    assert run(ours([]), same).status == "no_limits"
    assert run(ours([]), same, limits={"good": 5}).status == "inside"
    assert run(ours([]), same, limits={"good": 4}).status == "outside"
    # a limited number they did not give: not compared, even though what they did give agrees
    assert run(ours([]), same, limits={"good": 5, "oee": 2}).status == "not_compared"
    assert run(ours([]), same, limits={"good": 4, "oee": 2}).status == "outside"


def test_summary_counts_missing_shifts_as_not_compared():
    a = run(ours([]), theirs([], downtime_minutes=0), limits={"good": 5, "downtime_minutes": 10})
    b = run(ours([stop(60, 90)], good=700), theirs([], downtime_minutes=0, good=800), limits={"good": 5, "downtime_minutes": 10})
    c = run(ours([]), None, limits={"good": 5, "downtime_minutes": 10})
    s = summarize_shifts([a, b, c])
    assert (s.shifts, s.inside, s.outside, s.not_compared, s.no_limits) == (3, 1, 1, 1, 0)
    assert s.compared == 2 and s.not_compared_reasons == {"no_plant_number": 1}
    assert s.not_explained == {"good": 100.0}
    assert s.causes["downtime_minutes"] == {"only_ours": 30.0}


def test_clock_change_night():
    """Europe/London, 24 to 25 October 2026: the night shift is 9 hours and every minute of it counts once."""
    cal = Calendar(tz="Europe/London", shifts=(ShiftDef(name="N", start=time(22), end=time(6)),))
    w = next(w for w in shift_windows(cal, datetime(2026, 10, 24, 12, tzinfo=timezone.utc),
                                      datetime(2026, 10, 25, 12, tzinfo=timezone.utc)) if w.day.day == 24)
    assert (w.end - w.start) == timedelta(hours=9)
    s = CmpStop(start=datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc),
                end=datetime(2026, 10, 25, 2, 30, tzinfo=timezone.utc))         # across both 01:00s
    r = run(ours([s], good=900), theirs([s], window=(w.start, w.end), good=900, downtime_minutes=120, stops=1),
            start=w.start, end=w.end)
    assert row(r, "downtime_minutes").ours == 120 and row(r, "downtime_minutes").difference == 0
    assert row(r, "availability").ours == pytest.approx((540 - 120) / 540 * 100)
