"""Brief 344: what fixed it last time, how often and when; and when "I'm on it" lets go by itself. Synthetic only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from rules.machine_help import Past, history, released_by_running

T0 = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def past(what, days_ago, *, parts=(), kind="ticket", ref="t1"):
    return Past(what=what, at=T0 - timedelta(days=days_ago), kind=kind, ref=ref, parts=tuple(parts))


def test_the_same_words_are_one_fix_with_a_count_and_every_date():
    got = history([past("Cleared the starwheel", 9, parts=["BRG-6204"], ref="t1"),
                   past("cleared the  starwheel.", 2, ref="t2"),
                   past("Reset the guide rail", 5, ref="t3")])
    assert [(f.what, f.times) for f in got] == [("cleared the  starwheel.", 2), ("Reset the guide rail", 1)]
    assert got[0].last_at == T0 - timedelta(days=2) and got[0].ref == "t2"
    assert got[0].dates == (T0 - timedelta(days=2), T0 - timedelta(days=9))
    assert got[0].parts == ("BRG-6204",), "a part named on an older fix of the same words is kept"


def test_newest_first_not_most_frequent_and_bounded():
    many = [past("Old favourite", d, ref=f"o{d}") for d in (30, 31, 32)] + [past("Newest", 1, ref="n")]
    assert [f.what for f in history(many)] == ["Newest", "Old favourite"]
    assert len(history([past(f"fix {i}", i) for i in range(20)])) == 5
    assert history([past("   ", 1)]) == []


def test_a_closed_ticket_and_a_stop_reason_with_the_same_words_keep_their_kinds_apart():
    got = history([past("Jam at infeed", 3, kind="stop_reason", ref="s1"), past("Jam at infeed", 1, kind="ticket", ref="t1")])
    assert [(f.kind, f.times) for f in got] == [("ticket", 1), ("stop_reason", 1)]


# ---- released when the machine has run again for 5 minutes ------------------------------------------------------------

def test_still_stopped_keeps_the_claim():
    assert not released_by_running(at(1), [(at(0), None)], state="stopped", state_since=at(0), now=at(60))


def test_running_for_five_minutes_lets_go_and_not_a_moment_sooner():
    stops = [(at(0), at(10))]
    assert not released_by_running(at(1), stops, state="running", state_since=at(10), now=at(14.9))
    assert released_by_running(at(1), stops, state="running", state_since=at(10), now=at(15))


def test_a_short_restart_that_stops_again_keeps_the_claim():
    stops = [(at(0), at(10)), (at(13), None)]
    assert not released_by_running(at(1), stops, state="stopped", state_since=at(13), now=at(40))


def test_it_ran_long_enough_then_stopped_again_before_anyone_looked():
    stops = [(at(0), at(10)), (at(16), None)]
    assert released_by_running(at(1), stops, state="stopped", state_since=at(16), now=at(20))


def test_time_before_the_claim_does_not_count():
    # taken while the machine already ran (no data when tapped): five minutes from the tap, not from the restart
    assert not released_by_running(at(20), [], state="running", state_since=at(0), now=at(23))
    assert released_by_running(at(20), [], state="running", state_since=at(0), now=at(25))


def test_no_data_is_not_running():
    assert not released_by_running(at(1), [(at(0), at(2))], state="unknown", state_since=None, now=at(120))


def test_overlapping_and_unordered_stops_leave_no_false_gap():
    stops = [(at(8), at(30)), (at(0), at(10))]
    assert not released_by_running(at(1), stops, state="stopped", state_since=at(8), now=at(29))
