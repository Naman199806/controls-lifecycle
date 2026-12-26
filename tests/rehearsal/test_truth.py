"""The rehearsal's bookkeeping: what the plant did, worked out from its own publish log, and how it is compared with what
the product shows. Pure, no network. Every comparison is exact; only a shown gap takes time or parts out."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import truth as T

T0 = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def state(s, value, machine="M1"):
    return T.Reading("A", machine, "run_state", f"{machine}.State", at(s), value)


def good(s, value, machine="M1"):
    return T.Reading("A", machine, "good_count", f"{machine}.Good", at(s), value)


def reject(s, value, machine="M1"):
    return T.Reading("A", machine, "reject_count", f"{machine}.Reject", at(s), value)


LOG = [state(0, 1), good(0, 0), reject(0, 0), state(60, 3), good(60, 100), state(120, 1),
       good(180, 200), reject(180, 4), good(240, 300)]


def test_a_shift_without_gaps():
    m = T.machine(LOG, since=at(0), until=at(240), gaps=[], ideal_cycle_s=0.5)
    assert (m.good, m.reject, m.down_minutes, m.observed_minutes, m.stops) == (300, 4, 1.0, 4.0, 1)
    assert m.availability == pytest.approx(0.75)
    assert m.performance == pytest.approx(304 * 0.5 / 180)
    assert m.quality == pytest.approx(300 / 304)
    assert m.oee == pytest.approx(m.availability * m.performance * m.quality)


def test_a_gap_takes_out_its_time_and_every_count_step_that_touches_it():
    m = T.machine(LOG, since=at(0), until=at(240), gaps=[(at(90), at(200))], ideal_cycle_s=0.5)
    assert m.observed_minutes == pytest.approx((240 - 110) / 60)
    assert m.down_minutes == 0.5 and m.stops == 1          # 60..90; nothing inside the gap is called stopped or running
    assert m.good == 100                                   # only 0->60: the steps 60->180 and 180->240 touch the gap
    assert m.reject == 0                                   # its only step crossed the gap


def test_a_stop_cut_in_two_by_a_gap_is_two_stops():
    log = [state(0, 1), state(30, 0), state(150, 1)]
    m = T.machine(log, since=at(0), until=at(180), gaps=[(at(60), at(90))], ideal_cycle_s=0.5)
    assert m.stops == 2 and m.down_minutes == pytest.approx(1.5)


def test_readings_the_product_never_got_must_be_inside_a_gap():
    stored = {(r.address, r.ts) for r in LOG if r.ts not in (at(60), at(240))}
    lost = T.lost_outside_gaps(LOG, stored, {"A": [(at(50), at(70))]})
    assert [r.ts for r in lost] == [at(240)]
    assert T.lost_outside_gaps(LOG, stored, {"B": [(at(0), at(300))]})          # another connection's gap covers nothing


def test_a_stored_time_is_the_same_to_the_millisecond():
    stored = {(r.address, r.ts.replace(microsecond=0) + timedelta(microseconds=400)) for r in LOG}
    assert T.lost_outside_gaps(LOG, stored, {}) == []


def test_the_machine_holding_the_line_back_is_the_one_active_longest():
    log = [state(0, 1, "M1"), state(1, 1, "M2"), state(30, 2, "M1"), state(40, 1, "M1")]
    assert T.constraint(log, at(20)) == "M1"
    assert T.constraint(log, at(35)) == "M2"               # M1 waits for product: not active
    assert T.constraint(log, at(50)) == "M2"
    assert T.constraint([state(0, 1, "M1")], at(5)) is None    # one machine is no comparison


def test_compare_names_every_difference():
    m = T.machine(LOG, since=at(0), until=at(240), gaps=[], ideal_cycle_s=0.5)
    shown = {"good_count": 300, "scrap_count": 4, "unplanned_downtime_minutes": 1.0, "period_minutes": 4.0,
             "availability": 0.75, "performance": m.performance, "quality": m.quality, "oee": m.oee}
    assert all(c.ok for c in T.compare("M1", m, shown))
    bad = T.compare("M1", m, {**shown, "good_count": 299, "availability": 0.76})
    assert [c.what for c in bad if not c.ok] == ["M1 good parts", "M1 availability"]
    assert not T.compare("M1", m, {**shown, "oee": None})[-1].ok


def test_the_stops_of_a_shift_window_are_clipped_to_it():
    assert T.stops_in(LOG, at(90), at(240), gaps=[], since={"M1": at(0)}, until={"M1": at(240)}) == (1, 0.5)
    assert T.stops_in(LOG, at(0), at(240), gaps={"M1": [(at(60), at(90))]}, since={"M1": at(0)},
                      until={"M1": at(240)}) == (1, 0.5)


def test_time_is_counted_in_whole_seconds_as_the_product_counts_it():
    log = [state(0.9, 1), state(10.6, 0), state(20.2, 1)]
    m = T.machine(log, since=at(0.9), until=at(30.4), gaps=[], ideal_cycle_s=0.5)
    assert m.observed_minutes == pytest.approx(30 / 60) and m.down_minutes == pytest.approx(10 / 60)


def test_the_weekly_review_counts_time_with_any_machine_stopped():
    """rules.shift.rollup: "time union across machines". Two machines down together are not twice the time."""
    log = [state(0, 1), state(60, 3), state(120, 1), state(0, 1, "M2"), state(90, 3, "M2"), state(150, 1, "M2")]
    kw = {"gaps": [], "since": {"M1": at(0), "M2": at(0)}, "until": {"M1": at(240), "M2": at(240)}}
    assert T.stops_in(log, at(0), at(240), **kw) == (2, 2.0)
    assert T.stops_in(log, at(0), at(240), together=True, **kw) == (2, 1.5)
