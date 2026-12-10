"""Cell readers for any table (brief 145): the plant's locale for dates, durations with or without a unit,
times of day, counts, SQL NULLs. Every expected value worked out by hand."""
from __future__ import annotations

from datetime import datetime, time, timezone

import pytest

from parser.tables import (
    column_date_order, date_order_for_locale, duration_unit_for_header, guess_plain_unit, is_blank, read_count,
    read_datetime, read_duration, read_time_of_day,
)

UTC = timezone.utc


@pytest.mark.parametrize("locale,order", [("en-US", "month_first"), (None, "month_first"), ("es-MX", "day_first"),
                                          ("de_DE", "day_first"), ("en-GB", "day_first"), ("en", "month_first")])
def test_locale_order(locale, order):
    assert date_order_for_locale(locale) == order


def test_values_beat_the_locale_and_the_locale_settles_ties():
    assert column_date_order(["02/11/2026", "13/11/2026"], "en-US").order == "day_first"
    assert column_date_order(["02/11/2026", "13/11/2026"], "en-US").rule == "values"
    assert column_date_order(["11/13/2026"], "es-MX").order == "month_first"
    tie = column_date_order(["02/11/2026", "03/11/2026"], "es-MX")
    assert (tie.order, tie.rule) == ("day_first", "locale")
    assert column_date_order(["02/11/2026"], "en-US").order == "month_first"


def test_read_datetime_shapes():
    assert read_datetime("02/11/2026 06:10", order="day_first").value == datetime(2026, 11, 2, 6, 10, tzinfo=UTC)
    assert read_datetime("2026-11-02 06:10:00.000").value == datetime(2026, 11, 2, 6, 10, tzinfo=UTC)
    assert read_datetime("02-dic-2026").value == datetime(2026, 12, 2, tzinfo=UTC)
    assert read_datetime("2-Okt-2026").value == datetime(2026, 10, 2, tzinfo=UTC)
    assert read_datetime("NULL").rule == "empty"
    assert read_datetime("06:10").value is None
    assert read_datetime(time(6, 10)).value is None


@pytest.mark.parametrize("value,expected", [
    (time(6, 10), time(6, 10)), ("6:10", time(6, 10)), ("06:10:30", time(6, 10, 30)), ("6:10 PM", time(18, 10)),
    (0.25, time(6, 0)), (datetime(1899, 12, 30, 23, 40), time(23, 40)), ("2026-11-02 06:10", None), ("", None),
])
def test_time_of_day(value, expected):
    assert read_time_of_day(value) == expected


@pytest.mark.parametrize("value,unit,minutes", [
    ("1:30", "minutes", 90), ("90 min", "minutes", 90), ("1.5 h", "minutes", 90), ("1,5 h", "minutes", 90),
    ("45 minutos", "minutes", 45), ("1,5 Std", "minutes", 90), ("1800", "seconds", 30), (5400, "seconds", 90),
    ("30", "minutes", 30), ("0.5", "hours", 30), (time(1, 30), "minutes", 90), ("90 sec", "minutes", 2),
    ("5 h 05 min", "minutes", 305),
])
def test_durations(value, unit, minutes):
    assert read_duration(value, unit=unit).minutes == minutes


def test_duration_blank_and_bad():
    assert read_duration("NULL").minutes is None and read_duration("NULL").rule == "empty"
    assert read_duration("soon").rule == "unreadable"


@pytest.mark.parametrize("header,unit", [("DurationSec", "seconds"), ("Duration (min)", "minutes"),
                                         ("Downtime hrs", "hours"), ("Duración (minutos)", "minutes"),
                                         ("Duration", None), ("Dauer [h]", "hours")])
def test_unit_from_header(header, unit):
    assert duration_unit_for_header(header) == unit


def test_plain_numbers_unit_guess():
    assert guess_plain_unit(["30", "45", "20"])[0] == "minutes"
    assert guess_plain_unit([0.5, 1.5, 2])[0] == "hours"


@pytest.mark.parametrize("value,count", [(41250, 41250), ("41,250", 41250), ("41.250", 41250), ("310", 310),
                                         (310.0, 310), ("NULL", None)])
def test_counts(value, count):
    assert read_count(value)[0] == count


def test_bad_counts_have_a_problem():
    assert read_count("-3")[1] and read_count("2.5")[1] and read_count("lots")[1]


def test_nulls():
    assert all(is_blank(v) for v in (None, "", "NULL", "n/a", "-", "#N/A", float("nan")))
    assert not is_blank("0")
