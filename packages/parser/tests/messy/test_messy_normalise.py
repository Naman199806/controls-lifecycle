"""Tolerant cell readers (brief 118): dates, durations, quantities as plants type them."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from parser.messy import column_unit, numeric_date_order, parse_date, parse_duration, parse_quantity

UTC = timezone.utc


@pytest.mark.parametrize("raw,order,expected,rule", [
    ("2026-11-30 08:00", "month_first", datetime(2026, 11, 30, 8, 0, tzinfo=UTC), "iso"),
    ("2026-11-30T08:00:00Z", "month_first", datetime(2026, 11, 30, 8, 0, tzinfo=UTC), "iso"),
    ("2026-11-30 08:00+01:00", "month_first", datetime(2026, 11, 30, 7, 0, tzinfo=UTC), "iso"),
    ("11/30/2026 3:00 PM", "month_first", datetime(2026, 11, 30, 15, 0, tzinfo=UTC), "month_first"),
    ("12/01/2026 12:05 am", "month_first", datetime(2026, 12, 1, 0, 5, tzinfo=UTC), "month_first"),
    ("03/04/26", "month_first", datetime(2026, 3, 4, tzinfo=UTC), "month_first"),
    ("03/04/2026", "day_first", datetime(2026, 4, 3, tzinfo=UTC), "day_first"),
    ("30.11.2026 06:00", "day_first", datetime(2026, 11, 30, 6, 0, tzinfo=UTC), "day_first"),
    ("25-Nov-2026", "month_first", datetime(2026, 11, 25, tzinfo=UTC), "month_name"),
    ("Dec 2, 2026 2:15 PM", "month_first", datetime(2026, 12, 2, 14, 15, tzinfo=UTC), "month_name"),
    ("2 December 2026", "month_first", datetime(2026, 12, 2, tzinfo=UTC), "month_name"),
    ("46300", "month_first", datetime(2026, 10, 5, tzinfo=UTC), "excel_serial"),
    (46300.0625, "month_first", datetime(2026, 10, 5, 1, 30, tzinfo=UTC), "excel_serial"),
    (datetime(2026, 11, 30, 8, 0), "month_first", datetime(2026, 11, 30, 8, 0, tzinfo=UTC), "datetime"),
    (date(2026, 11, 30), "month_first", datetime(2026, 11, 30, tzinfo=UTC), "datetime"),
])
def test_dates_as_plants_type_them(raw, order, expected, rule):
    got = parse_date(raw, order=order)
    assert (got.value, got.rule) == (expected, rule)


@pytest.mark.parametrize("raw", ["TBD", "13/13/2026", "1234", "99999", "yesterday", "2026-02-30"])
def test_not_dates_are_reported_never_guessed(raw):
    got = parse_date(raw)
    assert got.value is None and got.rule == "unreadable" and got.problem


def test_empty_dates():
    assert parse_date("  ").rule == parse_date(None).rule == "empty"


def test_date_order_comes_from_the_column():
    assert numeric_date_order(["11/30/2026", "01/02/2026"]) == "month_first"
    assert numeric_date_order(["30.11.2026", "01.02.2026"]) == "day_first"
    assert numeric_date_order(["01/02/2026"]) == "month_first"           # nothing tells them apart: US default
    assert numeric_date_order(["30/11/2026", "11/30/2026"]) == "month_first"   # mixed: never swapped per row


@pytest.mark.parametrize("raw,unit,minutes,rule", [
    ("2 hrs", "hours", 120, "unit_in_cell"),
    ("90 min", "hours", 90, "unit_in_cell"),
    ("45m", "hours", 45, "unit_in_cell"),
    ("1h 30m", "hours", 90, "unit_in_cell"),
    ("1.5h", "minutes", 90, "unit_in_cell"),
    ("1 day", "hours", 1440, "unit_in_cell"),
    ("1:30", "hours", 90, "h_mm"),
    ("0:45:30", "hours", 46, "h_mm"),
    ("0.5", "hours", 30, "column_unit"),
    ("2,5", "hours", 150, "column_unit"),
    ("45", "minutes", 45, "column_unit"),
    (1.25, "hours", 75, "column_unit"),
    (timedelta(hours=1, minutes=15), "hours", 75, "h_mm"),
])
def test_durations_in_mixed_units(raw, unit, minutes, rule):
    got = parse_duration(raw, unit=unit)
    assert (got.minutes, got.rule) == (minutes, rule)


@pytest.mark.parametrize("raw,rule", [("a while", "unreadable"), ("-3", "unreadable"), ("", "empty"),
                                      ("-", "empty"), ("n/a", "empty"), (None, "empty"), ("9999 h", "too_long")])
def test_bad_durations(raw, rule):
    got = parse_duration(raw)
    assert got.minutes is None and got.rule == rule


def test_column_unit_from_header():
    assert column_unit("Breakdown dur. (min)") == "minutes"
    assert column_unit("Minutes down") == "minutes"
    assert column_unit("Down Time") == "hours"
    assert column_unit("Downtime (hrs)") == "hours"
    assert column_unit("Days down") == "days"


@pytest.mark.parametrize("raw,qty,rule", [
    ("2", 2, "number"), (3, 3, "number"), (2.0, 2, "number"), ("1 ea", 1, "number_with_unit"),
    ("3 pcs", 3, "number_with_unit"), ("four", 4, "word"), ("-", None, "empty"), ("", None, "empty"),
    ("2.5", None, "unreadable"), ("lots", None, "unreadable"), ("-1", None, "unreadable"),
])
def test_quantities(raw, qty, rule):
    got = parse_quantity(raw)
    assert (got.qty, got.rule) == (qty, rule)
