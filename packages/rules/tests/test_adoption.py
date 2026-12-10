"""rules.adoption (brief 148): are the techs using Racklore when a stop happens? Synthetic histories only."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

import pytest

from rules import adoption as ad
from rules import shift

UTC = timezone.utc
T0 = datetime(2027, 1, 4, 0, 0, tzinfo=UTC)          # a Monday
CAL = shift.Calendar(tz="UTC", shifts=(
    shift.ShiftDef("Day", time(6), time(14)),
    shift.ShiftDef("Late", time(14), time(22)),
    shift.ShiftDef("Night", time(22), time(6)),
))
WINDOW = dict(start=T0, end=T0 + timedelta(days=7))


def at(day: int, hh: int, mm: int = 0) -> datetime:
    return T0 + timedelta(days=day, hours=hh, minutes=mm)


def stop(sid: str, start: datetime, minutes: int = 20, machine: str | None = "m1") -> ad.StopIn:
    return ad.StopIn(id=sid, started_at=start, ended_at=start + timedelta(minutes=minutes), machine_id=machine)


def use(uid: str, when: datetime, *, kind="troubleshoot", channel="app", user="u-ana", machine: str | None = "m1",
        ok=True) -> ad.UseIn:
    return ad.UseIn(id=uid, at=when, kind=kind, channel=channel, user_key=user, machine_id=machine, ok=ok)


ANA = ad.MemberIn(user_key="u-ana", display_name="Ana Tech", role="maintenance", joined_at=at(-30, 8))
BOB = ad.MemberIn(user_key="u-bob", display_name="Bob Tech", role="maintenance", joined_at=at(-30, 8))
CARL = ad.MemberIn(user_key="u-carl", display_name="Carl Op", role="operator", joined_at=at(-20, 8))


def report(stops=(), uses=(), members=(), **kw):
    args = dict(calendar=CAL, chat_channel=True, coach=False, now=WINDOW["end"], **WINDOW)
    args.update(kw)
    return ad.compute(stops, uses, members, **args)


# ---- handled with Racklore (the function brief 147 calls) ---------------------------------------

def test_a_stop_is_handled_when_someone_used_racklore_during_it():
    s = stop("s1", at(0, 8))
    got = ad.handled_with_racklore([s], [use("a1", at(0, 8, 5))])
    assert (got.stops, got.handled, got.handled_ids, got.unhandled_ids) == (1, 1, ("s1",), ())
    assert got.source == ad.SOURCE


def test_use_on_another_machine_does_not_count_but_a_line_level_use_does():
    s = stop("s1", at(0, 8))
    assert ad.handled_with_racklore([s], [use("a1", at(0, 8, 5), machine="m2")]).handled == 0
    assert ad.handled_with_racklore([s], [use("a1", at(0, 8, 5), machine=None)]).handled == 1


def test_handled_window_has_a_grace_before_start_and_after_end():
    s = stop("s1", at(0, 8), minutes=20)
    before = at(0, 8) - ad.GRACE_BEFORE
    after = s.ended_at + ad.GRACE_AFTER
    assert ad.handled_with_racklore([s], [use("a", before)]).handled == 1
    assert ad.handled_with_racklore([s], [use("a", before - timedelta(seconds=1))]).handled == 0
    assert ad.handled_with_racklore([s], [use("a", after)]).handled == 1
    assert ad.handled_with_racklore([s], [use("a", after + timedelta(seconds=1))]).handled == 0


def test_a_failed_chat_question_is_not_use():
    s = stop("s1", at(0, 8))
    assert ad.handled_with_racklore([s], [use("c", at(0, 8, 2), channel="chat", user=None, ok=False)]).handled == 0


def test_an_open_stop_counts_use_until_the_open_limit():
    s = ad.StopIn(id="s1", started_at=at(0, 8), ended_at=None, machine_id="m1")
    assert ad.handled_with_racklore([s], [use("a", at(0, 8) + ad.OPEN_STOP_LIMIT)]).handled == 1
    assert ad.handled_with_racklore([s], [use("a", at(0, 8) + ad.OPEN_STOP_LIMIT + timedelta(minutes=1))]).handled == 0


def test_no_stops_gives_zero_not_an_error():
    got = ad.handled_with_racklore([], [use("a", at(0, 8))])
    assert (got.stops, got.handled, got.share) == (0, 0, None)


# ---- signals: by shift, by day, median minutes, channels -----------------------------------------

def test_median_minutes_from_stop_start_to_first_use():
    stops = [stop("s1", at(0, 8)), stop("s2", at(0, 9)), stop("s3", at(0, 10))]
    uses = [use("a", at(0, 8, 4)), use("b", at(0, 9, 10)), use("c", at(0, 9, 2)), use("d", at(0, 10, 7))]
    r = report(stops, uses)
    assert [x.minutes_to_first_use for x in r.stops] == [4.0, 2.0, 7.0]
    assert r.median_minutes == 4.0


def test_use_just_before_start_counts_as_zero_minutes():
    r = report([stop("s1", at(0, 8))], [use("a", at(0, 7, 58))])
    assert r.stops[0].minutes_to_first_use == 0.0


def test_by_shift_and_by_day_in_the_line_time_zone():
    cal = shift.Calendar(tz="America/Chicago", shifts=(shift.ShiftDef("Day", time(6), time(18)),
                                                       shift.ShiftDef("Night", time(18), time(6))))
    # 03:00 UTC Tuesday = 21:00 Monday in Chicago: Monday's night shift
    stops = [stop("s1", at(1, 3)), stop("s2", at(1, 15))]
    r = report(stops, [use("a", at(1, 15, 3))], calendar=cal)
    assert [(x.shift, x.day) for x in r.stops] == [("Night", date(2027, 1, 4)), ("Day", date(2027, 1, 5))]
    assert {(row.key, row.stops, row.handled) for row in r.by_shift} == {("Day", 1, 1), ("Night", 1, 0)}
    assert [(row.key, row.stops, row.handled) for row in r.by_day] == [("2027-01-04", 1, 0), ("2027-01-05", 1, 1)]


def test_without_a_calendar_shift_is_not_set():
    r = report([stop("s1", at(0, 8))], [], calendar=None)
    assert r.stops[0].shift is None
    assert [row.key for row in r.by_shift] == [ad.NO_SHIFT]


def test_channels_are_counted_separately_with_failures():
    uses = [use("a", at(0, 8)), use("p", at(0, 9), channel="phone"),
            use("c1", at(0, 10), channel="chat", user=None), use("c2", at(0, 11), channel="chat", user=None, ok=False),
            use("f", at(0, 12), channel="floor", kind="fix_logged")]
    r = report([], uses)
    by = {c.channel: c for c in r.by_channel}
    assert [c.channel for c in r.by_channel] == list(ad.CHANNELS)
    assert (by["app"].uses, by["phone"].uses, by["chat"].uses, by["chat"].failures, by["floor"].uses) == (1, 1, 1, 1, 1)
    assert by["chat"].label == "Slack / Teams" and by["floor"].label == "Floor tablet"


def test_kinds_are_counted():
    uses = [use("a", at(0, 8)), use("b", at(0, 8), kind="answer_rated"), use("c", at(0, 8), kind="fix_logged")]
    r = report([], uses)
    assert r.kinds == {"troubleshoot": 1, "answer_rated": 1, "fix_logged": 1}


def test_uses_and_stops_outside_the_window_are_ignored():
    r = report([stop("old", at(-1, 8))], [use("a", at(-1, 8, 1)), use("b", at(8, 8))])
    assert r.handled.stops == 0 and sum(c.uses for c in r.by_channel) == 0


# ---- team level by default, coaching view only for coaches ----------------------------------------

def test_by_role_counts_members_active_members_and_uses():
    uses = [use("a", at(0, 8)), use("b", at(0, 9)), use("c", at(0, 9), user="u-carl")]
    r = report([], uses, [ANA, BOB, CARL])
    roles = {x.role: x for x in r.by_role}
    assert (roles["maintenance"].members, roles["maintenance"].active, roles["maintenance"].uses) == (2, 1, 2)
    assert (roles["operator"].members, roles["operator"].active, roles["operator"].uses) == (1, 1, 1)


def test_use_by_someone_not_on_the_line_list_goes_to_other_role():
    r = report([], [use("a", at(0, 8), user="u-zed")], [ANA])
    assert {x.role: x.uses for x in r.by_role}[ad.OTHER_ROLE] == 1


def test_team_view_has_no_people():
    r = report([], [use("a", at(0, 8))], [ANA, BOB])
    assert r.people is None and r.coaching is False


def test_coaching_view_lists_people_by_name_never_ranked():
    uses = [use("a", at(0, 8)), use("b", at(0, 8, 1), user="u-bob"), use("c", at(0, 9), user="u-bob")]
    r = report([stop("s1", at(0, 8))], uses, [BOB, CARL, ANA], coach=True)
    assert r.coaching is True
    assert [p.display_name for p in r.people] == ["Ana Tech", "Bob Tech", "Carl Op"]       # by name, not by use
    bob = r.people[1]
    assert (bob.uses, bob.stops_helped, bob.last_used_at) == (2, 1, at(0, 9))
    assert not hasattr(bob, "rank")


# ---- nudges --------------------------------------------------------------------------------------

def test_three_unhandled_stops_in_a_row_on_one_shift_nudges_with_the_qr_code():
    stops = [stop("s1", at(0, 8)), stop("s2", at(1, 8)), stop("s3", at(2, 8)), stop("late", at(2, 15))]
    r = report(stops, [use("x", at(2, 15, 1))])
    n = [x for x in r.nudges if x.rule == "shift_no_use"]
    assert len(n) == 1
    assert n[0].refs == ("s1", "s2", "s3") and "Day" in n[0].title
    assert [t.key for t in n[0].try_this] == ["show_qr", "walkthrough"]
    assert n[0].audience == "team" and n[0].source == ad.SOURCE


def test_streak_needs_three_and_is_broken_by_a_handled_stop():
    stops = [stop("s1", at(0, 8)), stop("s2", at(1, 8)), stop("s3", at(2, 8)), stop("s4", at(3, 8))]
    r = report(stops, [use("x", at(1, 8, 1))])
    assert not [x for x in r.nudges if x.rule == "shift_no_use"]        # s3, s4 = two in a row
    r = report(stops[:2])
    assert not [x for x in r.nudges if x.rule == "shift_no_use"]


def test_shift_nudge_suggests_the_chat_channel_when_the_line_has_none():
    stops = [stop("s1", at(0, 8)), stop("s2", at(1, 8)), stop("s3", at(2, 8))]
    r = report(stops, chat_channel=False)
    n = next(x for x in r.nudges if x.rule == "shift_no_use")
    assert [t.key for t in n.try_this] == ["show_qr", "add_chat_channel", "walkthrough"]


def test_signed_up_never_used_is_named_only_in_the_coaching_view():
    new = ad.MemberIn(user_key="u-new", display_name="Nia New", role="maintenance", joined_at=at(0, 8))
    uses = [use("a", at(1, 8))]
    team = report([], uses, [ANA, BOB, CARL, new])
    n = next(x for x in team.nudges if x.rule == "never_used")
    assert "2 people" in n.title and "Bob" not in n.title + n.detail and n.refs == ()
    assert [t.key for t in n.try_this] == ["walkthrough"]
    coach = report([], uses, [ANA, BOB, CARL, new], coach=True)
    named = [x for x in coach.nudges if x.rule == "never_used"]
    assert [x.refs for x in named] == [("u-bob",), ("u-carl",)]
    assert all(x.audience == "coach" for x in named)
    assert "Bob Tech" in named[0].title


def test_someone_added_recently_is_not_nudged_yet():
    new = ad.MemberIn(user_key="u-new", display_name="Nia New", role="maintenance",
                      joined_at=WINDOW["end"] - ad.NEVER_USED_AFTER + timedelta(hours=1))
    assert not [x for x in report([], [], [new]).nudges if x.rule == "never_used"]


def test_a_use_before_the_window_means_not_never_used():
    r = report([], [], [ANA], ever_used={"u-ana"})
    assert not [x for x in r.nudges if x.rule == "never_used"]


def test_a_failing_channel_nudges():
    uses = [use("c1", at(0, 8), channel="chat", user=None, ok=False),
            use("c2", at(0, 9), channel="chat", user=None, ok=False),
            use("c3", at(0, 10), channel="chat", user=None)]
    r = report([], uses)
    n = next(x for x in r.nudges if x.rule == "channel_failing")
    assert n.refs == ("c1", "c2") and "Slack / Teams" in n.title
    assert [t.key for t in n.try_this] == ["check_chat_channel"]


def test_one_failure_among_many_is_not_failing():
    uses = [use("c1", at(0, 8), channel="chat", user=None, ok=False)] + [
        use(f"ok{i}", at(0, 9, i), channel="chat", user=None) for i in range(3)]
    assert not [x for x in report([], uses).nudges if x.rule == "channel_failing"]


def test_no_data_no_nudges_and_no_median():
    r = report()
    assert r.nudges == () and r.median_minutes is None and r.handled.share is None


def test_same_input_same_output_regardless_of_order():
    stops = [stop("s1", at(0, 8)), stop("s2", at(1, 8)), stop("s3", at(2, 8))]
    uses = [use("a", at(0, 8, 3)), use("b", at(1, 9))]
    assert report(stops, uses, [ANA, BOB]) == report(list(reversed(stops)), list(reversed(uses)), [BOB, ANA])


def test_window_is_limited():
    with pytest.raises(ValueError):
        report(start=T0, end=T0 + ad.MAX_WINDOW + timedelta(days=1))
    with pytest.raises(ValueError):
        report(start=T0, end=T0)


def test_calendar_from_rows_tolerates_a_bad_calendar():
    assert ad.calendar_from_rows("UTC", [{"name": "Day", "start": "06:00", "end": "14:00"}]).shifts[0].name == "Day"
    assert ad.calendar_from_rows("UTC", [{"name": "Day", "start": "6am"}]) is None
    assert ad.calendar_from_rows(None, None) is None
