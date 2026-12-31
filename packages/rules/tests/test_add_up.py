"""Brief 379: does one machine's counter add up to the parts counted over a shift? Synthetic readings."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from rules import signals as sg

START = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)
END = START + timedelta(hours=8)


def at(minutes: float, value) -> sg.Signal:
    return sg.Signal(machine_id="m", role="good_count", ts=START + timedelta(minutes=minutes), value=value)


def test_a_counter_that_only_went_up_adds_up():
    got = sg.add_up([at(-5, 100), at(0, 110), at(60, 150), at(480, 200), at(481, 900)], START, END)
    assert (got.first.value, got.last.value, got.difference, got.counted, got.reasons) == (110, 200, 90, 90, ())


def test_a_reading_exactly_on_the_end_is_in_the_shift_and_one_after_it_is_not():
    got = sg.add_up([at(0, 10), at(480 + 1 / 60_000_000, 20)], START, END)
    assert (got.difference, got.counted) == (0, 0)


def test_after_a_reset_the_new_reading_is_counted_and_the_reason_says_by_how_much():
    got = sg.add_up([at(0, 990), at(30, 998), at(60, 3), at(90, 10)], START, END)
    assert (got.difference, got.counted) == (-980, 18)
    assert [(r.kind, r.before, r.after, r.parts) for r in got.reasons] == [("reset", 998, 3, 998)]
    assert got.difference + sum(r.parts for r in got.reasons) == got.counted


def test_parts_across_a_stretch_that_was_not_read_are_named():
    gaps = [(START + timedelta(minutes=40), START + timedelta(minutes=50))]
    got = sg.add_up([at(0, 10), at(30, 20), at(60, 55), at(90, 60)], START, END, gaps)
    assert (got.difference, got.counted) == (50, 15)
    assert (got.not_read, got.reasons) == (35, ())     # brief 383: inside the period, so its parts are kept


def test_with_nothing_read_before_the_shift_the_first_reading_in_it_is_the_start():
    got = sg.add_up([at(20, 10), at(60, 25)], START, END)
    assert (got.first.value, got.difference, got.counted) == (10, 15, 15)
    assert [r.kind for r in got.reasons] == ["first_reading_late"]


def test_no_reading_at_all_cannot_say():
    got = sg.add_up([at(-5, "no number")], START, END)
    assert got.first is None and got.difference is None and got.counted is None
