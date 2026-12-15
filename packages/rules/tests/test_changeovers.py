"""Changeover detection and step timing rules (brief 216). Synthetic signals: one count sample a minute."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from rules import changeovers as co

T0 = datetime(2026, 12, 7, 6, 0, tzinfo=timezone.utc)
at = lambda m: T0 + timedelta(minutes=m)  # noqa: E731
CFG = co.Settings(ideal_rate_per_min=100)


def counter(*blocks):
    """blocks of (minutes, units per minute) -> one counter sample a minute, starting at minute 0."""
    total, m = 0, 0
    out = [co.Sample(at(0), 0)]
    for minutes, rate in blocks:
        for _ in range(minutes):
            m += 1
            total += rate
            out.append(co.Sample(at(m), total))
    return out


def products(*changes):
    return [co.ProductEvent(at(m), p) for m, p in changes]


def test_tag_change_from_last_good_part_to_first_part_at_90_percent():
    # runs A to minute 30, stands 20 min, ramps at 50/min for 5 min, then 95/min
    counts = counter((30, 100), (20, 0), (5, 50), (20, 95))
    got = co.detect(products((0, "A"), (33, "B")), counts, [], CFG, now=at(120))
    assert [(c.from_product, c.to_product, c.status, c.start, c.end) for c in got] == [("A", "B", "done", at(30), at(55))]
    assert got[0].minutes == 25


def test_a_short_spike_at_rate_does_not_end_the_changeover():
    counts = counter((30, 100), (10, 0), (2, 100), (10, 0), (20, 90))
    got = co.detect(products((0, "A"), (31, "B")), counts, [], CFG, now=at(120))
    assert got[0].end == at(52)          # exactly 90 per minute counts, and it held


def test_never_reaching_90_percent_has_no_end_and_no_minutes():
    counts = counter((30, 100), (10, 0), (60, 80))
    old = co.detect(products((0, "A"), (32, "B")), counts, [], CFG, now=at(30 + 13 * 60))
    assert (old[0].status, old[0].end, old[0].minutes) == ("never_reached_rate", None, None)
    fresh = co.detect(products((0, "A"), (32, "B")), counts, [], CFG, now=at(100))
    assert fresh[0].status == "in_progress"


def test_the_next_changeover_closes_the_search_of_the_one_before():
    counts = counter((30, 100), (10, 0), (30, 60), (10, 0), (20, 100))
    got = co.detect(products((0, "A"), (32, "B"), (72, "C")), counts, [], CFG, now=at(100))
    assert [(c.to_product, c.status, c.end) for c in got] == [("B", "never_reached_rate", None), ("C", "done", at(80))]


def test_a_changeover_stop_with_the_tag_change_is_one_changeover():
    # the operator picks the new recipe while old parts still run: the stop, not the tag, marks the end of A
    counts = counter((30, 100), (15, 0), (20, 100))
    stops = [co.ChangeStop("s1", at(30), at(45))]
    got = co.detect(products((0, "A"), (20, "B")), counts, stops, CFG, now=at(120))
    assert len(got) == 1 and (got[0].start, got[0].end, got[0].trigger) == (at(30), at(45), "tag_and_stop")


def test_a_changeover_stop_alone_is_a_changeover():
    counts = counter((30, 100), (12, 0), (20, 100))
    got = co.detect([], counts, [co.ChangeStop("s1", at(30), at(42))], CFG, now=at(120))
    assert (got[0].trigger, got[0].from_product, got[0].to_product, got[0].minutes) == ("stop", None, None, 12)


def test_an_open_changeover_stop_is_in_progress():
    got = co.detect([], counter((30, 100), (5, 0)), [co.ChangeStop("s1", at(30), None)], CFG, now=at(36))
    assert got[0].status == "in_progress" and got[0].end is None


def test_without_count_data_the_changeover_cannot_be_timed():
    got = co.detect(products((0, "A"), (32, "B")), [], [], CFG, now=at(100))
    assert (got[0].status, got[0].minutes) == ("no_count_data", None)


def test_a_flickering_tag_is_not_two_changeovers():
    ev = [co.ProductEvent(at(0), "A"), co.ProductEvent(at(10), "B"), co.ProductEvent(at(10) + timedelta(seconds=20), "A")]
    assert co.detect(ev, counter((30, 100)), [], CFG, now=at(60)) == []


def test_a_counter_reset_is_not_negative_output_and_ideal_rate_can_be_per_product():
    counts = counter((30, 100), (10, 0))
    counts += [co.Sample(at(40 + i), 45 * i) for i in range(1, 16)]          # counter restarted at 0, 45/min
    cfg = co.Settings(ideal_rate_per_min=100, ideal_by_product={"B": 50})
    got = co.detect(products((0, "A"), (32, "B")), counts, [], cfg, now=at(100))
    assert got[0].end == at(40)


def test_step_minutes_are_from_the_previous_tap_and_undo_removes_a_tap():
    taps = [co.Tap("a", at(4)), co.Tap("b", at(10)), co.Tap("c", at(12)), co.Tap("c", at(13), undo=True), co.Tap("c", at(19))]
    assert co.step_minutes(at(0), taps) == {"a": 4, "b": 6, "c": 9}
    assert co.step_minutes(at(5), [co.Tap("x", at(2)), co.Tap("y", at(8))]) == {"y": 3}     # done before the start: not timed


def test_step_statistics_and_the_three_that_vary_most():
    runs = [{"a": 5, "b": 2, "c": 9, "d": 1}, {"a": 15, "b": 2, "c": 11, "d": 1}, {"a": 7, "b": 3, "c": 30, "d": 1}]
    stats = co.step_stats([("a", "A", "internal", 6), ("b", "B", "external", None), ("c", "C", "internal", 10), ("d", "D", "internal", 1)], runs)
    assert [(s["id"], s["median"], s["best"], s["target"]) for s in stats][:2] == [("a", 7, 5, 6), ("b", 2, 2, None)]
    assert co.most_variable(stats) == ["c", "a", "b"]        # d never varies; two samples would be too few
    assert co.most_variable(co.step_stats([("a", "A", "internal", None)], runs[:2])) == []


def test_weekly_minutes_use_the_plant_time_zone():
    got = co.weekly([(datetime(2026, 12, 6, 23, 30, tzinfo=timezone.utc), 30.0), (at(0), 20.0)], "Europe/Berlin")
    assert got == [{"week": "2026-12-07", "count": 2, "total_minutes": 50.0, "average_minutes": 25.0}]


def test_the_fix_check_compares_median_minutes_before_and_after():
    done = at(0).date()
    before = [(at(-60 * 24 * i), 40.0) for i in range(1, 5)]
    after = [(at(60 * 24 * i), 30.0) for i in range(1, 4)]
    check = lambda b, a, now: co.verify(b, a, done, now=at(60 * 24 * now))["state"]  # noqa: E731
    assert check(before, after, 20) == "working"
    assert check(before, [(t, 35.0) for t, _ in after], 20) == "not_working"
    assert check(before, after[:2], 20) == "too_early"
    assert check(before, after, 10) == "too_early"
    assert check(before[:1], after, 20) == "no_baseline"
