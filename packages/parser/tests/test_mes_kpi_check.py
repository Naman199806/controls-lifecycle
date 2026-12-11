"""Brief 161: the MES importer prefers an exact duration, and accepts per-shift plant-reported KPIs.

Synthetic rows shaped like an Evocon export: end times to the whole minute, the exact duration in its own column.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from parser.mes import import_mes

UTC = timezone.utc
STOPS_MAP = {"start": "Stop start time", "end": "Stop end time", "duration_minutes": "Stop duration (min)",
             "line_ref": "Line"}


def stops(*rows: str) -> bytes:
    return ("Line,Stop start time,Stop end time,Stop duration (min),Stop type\n" + "\n".join(rows) + "\n").encode()


# ---- duration rule ------------------------------------------------------------------------------------------

def test_exact_duration_wins_when_it_agrees_with_the_end_time():
    # The end is cut to the minute (10:01); the duration column has the exact 3.8 minutes.
    r = import_mes(stops("Brick line,2025-09-22 10:58,2025-09-22 11:01,3.8,Unplanned"), kind="downtime", column_map=STOPS_MAP)
    [ev] = r.events
    assert ev.end - ev.start == timedelta(minutes=3.8)
    assert ev.duration_minutes == 3.8
    assert r.warnings == []


def test_end_and_duration_within_one_minute_count_as_agreeing():
    r = import_mes(stops("Brick line,2025-09-22 10:00,2025-09-22 10:10,9.0,Unplanned"), kind="downtime", column_map=STOPS_MAP)
    assert r.events[0].duration_minutes == 9
    assert r.warnings == []


def test_end_kept_with_a_row_warning_when_they_disagree_by_more_than_a_minute():
    r = import_mes(stops("Brick line,2025-09-22 10:00,2025-09-22 10:30,12.5,Unplanned"), kind="downtime", column_map=STOPS_MAP)
    [ev] = r.events
    assert ev.end == datetime(2025, 9, 22, 10, 30, tzinfo=UTC)
    [w] = r.warnings
    assert w.row_number == 2
    assert "30" in w.message and "12.5" in w.message and "end time" in w.message


def test_end_only_and_duration_only_still_work():
    only_end = ("Line,Start,End\nBrick line,2025-09-22 10:00,2025-09-22 10:07\n").encode()
    only_dur = ("Line,Start,Duration (min)\nBrick line,2025-09-22 10:00,6.5\n").encode()
    assert import_mes(only_end).events[0].duration_minutes == 7
    assert import_mes(only_dur).events[0].duration_minutes == 6.5


def test_a_bad_duration_beside_a_good_end_keeps_the_end_and_warns():
    r = import_mes(stops("Brick line,2025-09-22 10:00,2025-09-22 10:07,n/a,Unplanned"), kind="downtime", column_map=STOPS_MAP)
    assert r.events[0].duration_minutes == 7
    assert "duration" in r.warnings[0].message


# ---- plant-reported KPIs on production counts --------------------------------------------------------------

COUNTS_MAP = {"date": "Shift date", "line_ref": "Line", "start": "Shift start", "shift_minutes": "Shift minutes",
              "good": "Good", "total": "Total", "ideal_cycle_seconds": "Ideal cycle (s)"}


def counts(header_extra: str, *rows: str) -> bytes:
    head = "Shift date,Line,Shift start,Shift minutes,Good,Total,Ideal cycle (s)" + header_extra
    return (head + "\n" + "\n".join(rows) + "\n").encode()


def test_plant_kpis_as_fractions_are_read_and_kept_on_the_run():
    data = counts(",Availability,Performance,Quality,OEE,Ideal cycle basis",
                  "2025-09-23,Brick line,07:15,495,26350,26416,0.7,0.6236,1.0229,0.9975,0.5891,derived")
    r = import_mes(data, kind="production", column_map=COUNTS_MAP)
    [run] = r.runs
    assert (run.plant_availability, run.plant_performance, run.plant_quality, run.plant_oee) == (
        0.6236, 1.0229, 0.9975, 0.5891)
    assert run.ideal_cycle_basis == "derived"
    assert r.warnings == []


def test_plant_kpis_in_percent_are_scaled():
    data = counts(",Availability %,Performance %,Quality %,OEE %",
                  "2025-09-23,Brick line,07:15,495,26350,26416,0.7,62.36,102.29,99.75,58.91",
                  "2025-09-24,Brick line,07:15,480,21490,21594,0.7,78.33%,95.72,99.51,0.8")
    r = import_mes(data, kind="production", column_map=COUNTS_MAP)
    a, b = r.runs
    assert a.plant_availability == pytest.approx(0.6236) and a.plant_performance == pytest.approx(1.0229)
    assert b.plant_availability == pytest.approx(0.7833)
    # The column is in percent (other cells are above 1.5), so 0.8 means 0.8%, not 80%.
    assert b.plant_oee == pytest.approx(0.008)


def test_plant_kpis_are_optional_and_bad_values_are_left_out_with_a_warning():
    plain = counts("", "2025-09-23,Brick line,07:15,495,26350,26416,0.7")
    assert import_mes(plain, kind="production", column_map=COUNTS_MAP).runs[0].plant_oee is None
    bad = counts(",OEE,Ideal cycle basis", "2025-09-23,Brick line,07:15,495,26350,26416,0.7,abc,guessed")
    r = import_mes(bad, kind="production", column_map=COUNTS_MAP)
    [run] = r.runs                                   # the counts still import
    assert run.plant_oee is None and run.ideal_cycle_basis is None
    assert [w.row_number for w in r.warnings] == [2, 2]
    assert "OEE" in r.warnings[0].message and "basis" in r.warnings[1].message


def test_a_plant_kpi_above_200_percent_is_left_out():
    data = counts(",Quality", "2025-09-23,Brick line,07:15,495,26350,26416,0.7,250%")
    r = import_mes(data, kind="production", column_map=COUNTS_MAP)
    assert r.runs[0].plant_quality is None and "quality" in r.warnings[0].message.lower()
