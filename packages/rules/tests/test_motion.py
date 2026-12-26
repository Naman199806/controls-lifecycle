"""Brief 341: the parts per minute the 3D view draws, from a counter's readings. Synthetic values only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from rules import motion

T0 = datetime(2026, 3, 10, 6, 0, tzinfo=timezone.utc)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def shape(steps):
    return [((s.start - T0).total_seconds(), (s.end - T0).total_seconds(), s.per_min) for s in steps]


def test_rate_is_parts_over_time_between_readings():
    got = motion.rate_steps([(at(0), 0), (at(60), 100), (at(120), 160)])
    assert shape(got) == [(0, 60, 100.0), (60, 120, 60.0)]


def test_readings_closer_than_a_minute_are_taken_together_so_whole_part_counting_does_not_wobble():
    got = motion.rate_steps([(at(0), 0), (at(20), 33), (at(40), 66), (at(60), 100), (at(70), 116)])
    assert shape(got) == [(0, 70, 99.4286)]                       # the short tail joins the step before it


def test_a_flat_counter_is_a_rate_of_zero_not_a_missing_one():
    assert shape(motion.rate_steps([(at(0), 500), (at(60), 500)])) == [(0, 60, 0.0)]


def test_a_counter_that_goes_back_is_not_a_rate():
    got = motion.rate_steps([(at(0), 500), (at(60), 600), (at(120), 3), (at(180), 63)])
    assert shape(got) == [(0, 60, 100.0), (60, 120, None), (120, 180, 60.0)]


def test_a_stretch_longer_than_the_limit_or_one_that_could_not_be_read_is_not_filled_in():
    got = motion.rate_steps([(at(0), 0), (at(600), 1000)])
    assert shape(got) == [(0, 600, None)]
    got = motion.rate_steps([(at(0), 0), (at(60), 100), (at(120), 200)], gaps=[(at(70), at(80))])
    assert shape(got) == [(0, 60, 100.0), (60, 120, None)]


def test_one_reading_or_none_gives_no_rate():
    assert motion.rate_steps([]) == [] and motion.rate_steps([(at(0), 5)]) == []


def test_neighbouring_steps_with_the_same_rate_are_one():
    got = motion.rate_steps([(at(0), 0), (at(60), 100), (at(120), 200), (at(180), 300)])
    assert shape(got) == [(0, 180, 100.0)]


def test_a_count_is_old_after_twice_its_usual_spacing_within_limits():
    every = lambda s: [(at(i * s), i) for i in range(6)]  # noqa: E731
    assert motion.old_after(every(60)) == timedelta(seconds=150)
    assert motion.old_after(every(90)) == timedelta(seconds=210)
    assert motion.old_after(every(900)) == motion.FRESH
    assert motion.old_after([]) == motion.OLD_MIN


def test_the_newest_run_state_reading_says_whether_the_machine_runs():
    assert motion.running("1", {"running": [1], "stopped": [0]}) is True
    assert motion.running("3", {}) is False                       # the default rule: 3 is a fault
    assert motion.running("what", {}) is None
    assert motion.running(None, {}) is None
    assert motion.running("1", {"running": [7], "stopped": [7]}) is None   # a bad rule decides nothing
