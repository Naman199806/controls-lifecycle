"""How long an open item has been carried, and what is suggested for the first hour (brief 359). Sample data."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from rules import carried as c
from rules.shift import Calendar, ShiftDef

UTC = timezone.utc
CAL = Calendar(tz="UTC", shifts=(ShiftDef("Early", time(6), time(14)), ShiftDef("Late", time(14), time(22)),
                                 ShiftDef("Night", time(22), time(6))))


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def test_shifts_are_counted_from_the_calendar():
    # Opened Tuesday 22 Dec 23:00 (night shift); looked at when Wednesday night ends: Tue night, Wed early, late.
    got = c.carried(CAL, at(22, 23), at(23, 22))
    assert (got.count, got.unit, got.since, got.since_shift) == (3, "shifts", date(2026, 12, 22), "Night")
    assert c.carried(CAL, at(22, 23), at(24, 6)).count == 4


def test_opened_after_midnight_belongs_to_the_night_that_started_the_day_before():
    got = c.carried(CAL, at(23, 2), at(23, 14))
    assert (got.count, got.since, got.since_shift) == (2, date(2026, 12, 22), "Night")


def test_no_calendar_counts_days():
    got = c.carried(None, at(22, 23), at(25, 8))
    assert (got.count, got.unit, got.since, got.since_shift) == (3, "days", date(2026, 12, 22), None)


def test_long_carried_items_are_counted_beyond_the_calendar_window_limit():
    got = c.carried(CAL, datetime(2026, 9, 1, 7, tzinfo=UTC), datetime(2026, 12, 10, 14, tzinfo=UTC))
    assert got.count == 100 * 3 + 1


def test_words():
    now = at(23, 22)
    assert c.words(c.carried(CAL, at(22, 23), now), now) == "open for 3 shifts, since Tuesday night"
    assert c.words(c.carried(CAL, at(23, 15), now), now) == "open for 1 shift, since Wednesday, Late shift"
    assert c.words(c.carried(None, at(12, 9), now), now) == "open for 11 days, since 12 Dec"
    assert c.words(c.carried(None, at(23, 9), now), now) == "opened today"
    assert c.words(c.carried(CAL, at(23, 22), now), now) == "new, not yet through a shift"


def test_weekly_review_limits():
    assert not c.carried_too_long(c.Carried(5, "shifts", date(2026, 12, 1), "Late"))
    assert c.carried_too_long(c.Carried(6, "shifts", date(2026, 12, 1), "Late"))
    assert c.carried_too_long(c.Carried(6, "days", date(2026, 12, 1), None))
    assert not c.older_than_a_week(at(16, 8), at(23, 8))
    assert c.older_than_a_week(at(16, 7), at(23, 8))


def item(ref, *, safety=False, stops=False, due=None, opened=at(20, 8)):
    return c.Item(ref=ref, safety=safety, stops_line=stops, due_on=due, opened_at=opened)


def test_first_hour_is_safety_then_stops_then_due_and_never_more_than_three():
    today = date(2026, 12, 23)
    got = c.suggest([
        item("quiet"), item("later", due=today + timedelta(days=1)), item("due", due=today),
        item("stop-new", stops=True, opened=at(22, 8)), item("stop-old", stops=True, opened=at(21, 8)),
        item("guard", safety=True),
    ], today)
    assert [(s.ref, s.why) for s in got] == [("guard", "safety"), ("stop-old", "stops"), ("stop-new", "stops")]
    assert [(s.ref, s.why) for s in c.suggest([item("quiet"), item("due", due=today - timedelta(days=2))], today)] == [("due", "due")]
    assert c.suggest([item("quiet")], today) == []
