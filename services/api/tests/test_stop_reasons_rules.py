"""Stop reasons (brief 211): suggestion rules, split, merge and coverage math. Pure: no database, no network, no LLM."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from api import stop_reasons_rules as r

T0 = datetime(2027, 1, 12, 6, 0, tzinfo=timezone.utc)
REASONS = {
    "jam": r.Reason("jam", "Jam at infeed", "Breakdown › Filler › Jam at infeed", "breakdowns"),
    "lbl": r.Reason("lbl", "Label roll empty", "Minor stop › Labeller › Label roll empty", "minor_stops"),
}


def stop(i: str, start_min: float, dur: float | None, machine="m1", fault=None, planned=False) -> r.StopRec:
    s = T0 + timedelta(minutes=start_min)
    return r.StopRec(i, machine, s, None if dur is None else s + timedelta(minutes=dur), fault, planned)


def given(s: r.StopRec, reason="jam", segment=0) -> r.Given:
    return r.Given(s.id, segment, reason, REASONS[reason].label, s.fault_code, T0)


# ---- suggestions ---------------------------------------------------------------------------------------------

def test_fault_map_wins_and_says_where_it_came_from():
    s = stop("a", 100, 12, fault=" f21")
    got = r.suggest(s, reasons=REASONS, fault_map={"F21": "jam"}, earlier=[])
    assert got and got.rule == "fault_map" and got.text == "Suggested: Jam at infeed (fault F21)"


def test_unmapped_fault_falls_back_to_the_last_stop_with_the_same_fault():
    prev = stop("p", 0, 10, fault="F7")                     # ended at +10
    s = stop("a", 50, 5, fault="f7")                        # 40 minutes after
    got = r.suggest(s, reasons=REASONS, fault_map={}, earlier=[(prev, given(prev, "lbl"))])
    assert got and got.rule == "same_as_last_stop" and got.reason_id == "lbl"
    assert "F7" in got.text and "60 minutes" in got.basis


def test_the_newest_earlier_stop_decides():
    a, b = stop("a", 0, 5, fault="F7"), stop("b", 20, 5, fault="F7")
    s = stop("s", 40, 5, fault="F7")
    got = r.suggest(s, reasons=REASONS, fault_map={}, earlier=[(a, given(a, "jam")), (b, given(b, "lbl"))])
    assert got and got.reason_id == "lbl"


@pytest.mark.parametrize("name,prev,s", [
    ("older than one hour", stop("p", 0, 5, fault="F7"), stop("s", 70, 5, fault="F7")),
    ("another machine", stop("p", 0, 5, machine="m2", fault="F7"), stop("s", 20, 5, fault="F7")),
    ("another fault", stop("p", 0, 5, fault="F8"), stop("s", 20, 5, fault="F7")),
    ("later than this stop", stop("p", 30, 5, fault="F7"), stop("s", 20, 5, fault="F7")),
])
def test_no_suggestion_when_the_rule_does_not_hold(name, prev, s):
    assert r.suggest(s, reasons=REASONS, fault_map={}, earlier=[(prev, given(prev))]) is None, name


def test_no_fault_code_no_suggestion_and_no_guessing():
    prev = stop("p", 0, 5)
    assert r.suggest(stop("s", 20, 5), reasons=REASONS, fault_map={"": "jam"}, earlier=[(prev, given(prev))]) is None


def test_a_mapped_reason_that_is_not_in_the_tree_is_not_suggested():
    s = stop("s", 20, 5, fault="F1")
    assert r.suggest(s, reasons=REASONS, fault_map={"F1": "retired"}, earlier=[]) is None


# ---- tiles and the long-stop prompt --------------------------------------------------------------------------

def test_top_tiles_are_most_used_first_capped_at_six_and_stable():
    hist = ["a"] * 5 + ["b"] * 3 + ["c"] * 3 + list("defgh") + ["gone"] * 9
    assert r.top_reason_ids(hist, "abcdefgh") == ["a", "b", "c", "d", "e", "f"]


def test_long_finished_unplanned_stop_asks_now():
    assert r.needs_reason_now(stop("a", 0, 11), has_reason=False)
    assert not r.needs_reason_now(stop("a", 0, 10), has_reason=False), "exactly the threshold is not longer"
    assert not r.needs_reason_now(stop("a", 0, 30), has_reason=True)
    assert not r.needs_reason_now(stop("a", 0, 30, planned=True), has_reason=False)
    assert not r.needs_reason_now(stop("a", 0, None), has_reason=False), "still running"
    assert r.needs_reason_now(stop("a", 0, 6), has_reason=False, threshold_min=5), "the plant sets the threshold"


# ---- split ---------------------------------------------------------------------------------------------------

def test_split_cuts_inside_the_stop_and_leaves_the_stop_alone():
    s = stop("a", 0, 30)
    (a0, a1), (b0, b1) = r.split(s, T0 + timedelta(minutes=12))
    assert (a0, a1, b0, b1) == (s.started_at, T0 + timedelta(minutes=12), T0 + timedelta(minutes=12), s.ended_at)
    assert s.ended_at == T0 + timedelta(minutes=30)


@pytest.mark.parametrize("at", [0, 0.5, 29.5, 30, 45, -5])
def test_split_refuses_a_cut_that_leaves_a_part_under_a_minute(at):
    with pytest.raises(r.StopRuleError):
        r.split(stop("a", 0, 30), T0 + timedelta(minutes=at))


def test_a_running_stop_cannot_be_split_and_the_time_needs_a_zone():
    with pytest.raises(r.StopRuleError):
        r.split(stop("a", 0, None), T0 + timedelta(minutes=5))
    with pytest.raises(r.StopRuleError):
        r.split(stop("a", 0, 30), datetime(2027, 1, 12, 6, 10))


# ---- merge ---------------------------------------------------------------------------------------------------

def test_two_short_close_stops_of_one_machine_merge():
    r.check_merge([stop("a", 0, 3), stop("b", 10, 4)])


@pytest.mark.parametrize("stops,done", [
    ([stop("a", 0, 3)], ()),
    ([stop("a", 0, 3), stop("b", 10, 3, machine="m2")], ()),
    ([stop("a", 0, 3), stop("b", 10, 3)], ("b",)),
    ([stop("a", 0, 3), stop("b", 10, None)], ()),
    ([stop("a", 0, 3), stop("b", 10, 3, planned=True)], ()),
    ([stop("a", 0, 3), stop("b", 10, 11)], ()),
    ([stop("a", 0, 3), stop("b", 45, 3)], ()),
    ([stop("a", 0, 8), stop("b", 5, 3)], ()),
    ([stop(str(i), i * 10, 3) for i in range(6)], ()),
])
def test_merge_refuses(stops, done):
    with pytest.raises(r.StopRuleError):
        r.check_merge(stops, with_reason=done)


# ---- coverage ------------------------------------------------------------------------------------------------

W1 = r.Window("early", "Early", T0, T0 + timedelta(hours=8))
W2 = r.Window("late", "Late", T0 + timedelta(hours=8), T0 + timedelta(hours=16))


def test_coverage_is_minutes_with_a_reason_over_unplanned_minutes():
    a, b, c = stop("a", 0, 30), stop("b", 60, 10), stop("c", 90, 20, planned=True)
    rows = r.coverage([W1], [a, b, c], [given(a)])
    assert rows[0].downtime_minutes == 40 and rows[0].with_reason_minutes == 30 and rows[0].pct == 75.0


def test_a_window_with_no_downtime_has_no_number_not_100():
    rows = r.coverage([W1, W2], [stop("a", 0, 10)], [given(stop("a", 0, 10))])
    assert rows[1].pct is None and rows[0].pct == 100.0
    assert r.overall(rows) == 100.0 and r.overall([rows[1]]) is None


def test_a_stop_over_the_shift_edge_counts_its_minutes_in_each_shift():
    s = stop("a", 8 * 60 - 10, 30)                      # 10 min early shift, 20 min late shift
    rows = r.coverage([W1, W2], [s], [given(s)])
    assert [x.downtime_minutes for x in rows] == [10.0, 20.0] and rows[0].pct == rows[1].pct == 100.0


def test_split_parts_are_covered_one_by_one():
    s = stop("a", 0, 30)
    split_at = T0 + timedelta(minutes=10)
    only_first = r.coverage([W1], [s], [given(s, segment=0)], {"a": split_at})
    assert only_first[0].with_reason_minutes == 10 and only_first[0].pct == 33.3
    both = r.coverage([W1], [s], [given(s, segment=0), given(s, "lbl", segment=1)], {"a": split_at})
    assert both[0].pct == 100.0


def test_a_running_stop_is_not_counted_yet_and_a_whole_reason_given_before_a_split_covers_nothing_extra():
    assert r.coverage([W1], [stop("a", 0, None)], [])[0].pct is None
    s = stop("a", 0, 30)
    rows = r.coverage([W1], [s], [given(s, segment=0)], {"a": T0 + timedelta(minutes=20)})
    assert rows[0].with_reason_minutes == 20, "segment 1 still has no reason of its own"


def test_day_windows_fallback_is_whole_days_ending_now():
    ws = r.day_windows(T0, 3)
    assert len(ws) == 3 and ws[-1].end == T0 and ws[0].start == T0 - timedelta(days=3)
