"""Brief 160: converters for the two public datasets and the independent OEE calculation (synthetic fixtures)."""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.public_proof import convert as cv  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
HC = FIX / "heavy_clay"


def test_piade_keeps_only_downtime_intervals_as_stops():
    got = cv.read_piade(FIX / "piade" / "raw_data.csv")
    assert got.type_counts == {"production": 80, "downtime": 80, "idle": 80}
    assert len(got.stops) == 80 and got.skipped == 0
    first = got.stops[0]
    assert (first.machine, first.alarm) == ("s_1", "A_065")
    assert first.start == datetime(2020, 1, 1, 6, 20, tzinfo=timezone.utc)
    assert first.minutes == 2.0                                   # from the dataset's elapsed (ms)
    assert {s.machine for s in got.stops} == {"s_1", "s_2"}


def test_piade_skips_rows_without_a_readable_interval(tmp_path):
    p = tmp_path / "raw.csv"
    p.write_text("interval_start,equipment_ID,alarm,type,start,end,elapsed,pi,po,speed\n"
                 "x,s_1,A_1,downtime,10,5,0,0,0,0\n"                       # ends before it starts
                 "x,s_1,A_1,downtime,,5,0,0,0,0\n"                          # no start
                 "x,s_1,A_1,downtime,100,160.5,60500,0,0,0\n", encoding="utf-8")
    got = cv.read_piade(p)
    assert len(got.stops) == 1 and got.skipped == 2
    assert got.stops[0].minutes == pytest.approx(60.5 / 60)


def test_piade_stop_table_is_one_csv_per_machine_with_seconds():
    stops = cv.read_piade(FIX / "piade" / "raw_data.csv").stops
    text = cv.piade_stop_table([s for s in stops if s.machine == "s_2"]).decode("utf-8").splitlines()
    assert text[0] == "Machine,Alarm,Start,End"
    assert text[1] == "s_2,A_005,2020-01-01 06:20:00,2020-01-01 06:23:00"
    assert len(text) == 1 + 30


def test_heavy_clay_stop_log_reads_both_header_spellings():
    before = cv.read_stop_log(HC / "DowntimeDataset.csv")
    after = cv.read_stop_log(HC / "DowntimeDataset_afterLSS.csv")
    assert len(before.rows) == 35 and len(after.rows) == 25      # blank trailing rows are not stops
    assert before.first_day == date(2025, 9, 22) and before.last_day == date(2025, 10, 3)
    assert after.first_day == date(2026, 1, 30) and after.last_day == date(2026, 2, 12)
    assert before.stop_types == {"Planned - Included in OEE": 5, "Unplanned": 30}
    assert before.unplanned_minutes == 10 * 40
    assert before.locations == ("CUTTER", "EXTRUDER PRESS", "HACKING STATION")
    assert before.rows[2]["extra_text"] == "ΒΛΑΒΗ ΒΑΛΒΙΔΑΣ"


def test_independent_oee_number_uses_only_the_oee_files():
    b = cv.read_oee(HC / "OEEdataset.csv")
    a = cv.read_oee(HC / "OEEdataset_afterLSS.csv")
    assert (b.days, a.days) == (10, 10)
    assert b.unplanned_seconds == 10 * 40 * 60 and a.unplanned_seconds == 10 * 22 * 60
    ind = cv.independent_recovered(b, a, before_days=12, after_days=14)
    # 400 min / 12 days x 30 = 1000; 220 min / 14 days x 30 = 471.4; 1000 - 471.4 = 528.6
    assert ind == {"before_minutes_per_month": 1000.0, "after_minutes_per_month": 471.4,
                   "recovered_minutes_per_month": 528.6}


def test_heavy_clay_mapping_is_what_a_person_confirms():
    m = cv.heavy_clay_mapping(["Date", "Product code", "Stop group", "Stop", "Stop type", "Stop Location",
                               "Extra text", "Stop start time", "Stop end time", "Stop duration (min) (TTR)", ""],
                              proposed={"Date": "date", "Stop type": "planned", "Stop start time": "start",
                                        "Stop end time": "end", "Stop duration (min) (TTR)": "duration"})
    assert m["Stop"] == "fault_code" and m["Stop Location"] == "machine" and m["Stop group"] == "reason"
    assert m["Product code"] == "notes" and m["Extra text"] == "notes" and m[""] == "skip"
    assert m["Stop start time"] == "start" and m["Stop type"] == "planned"


def test_a_reason_that_vanished_is_found_renamed_through_the_before_log_free_text(tmp_path):
    head = "Date,Productcode,StopGroup,Stop,StopType,StopLocation,ExtraText,StopStartTime,StopEndTime,StopDuration(min)\n"
    (tmp_path / "b.csv").write_text(head +
        "1/5/26,K,FAILURE,MECHANICAL FAILURE,Unplanned,CUTTER,WIRE FAILURE,2026-01-05 08:00,2026-01-05 08:10,10\n"
        "1/5/26,K,FAILURE,MECHANICAL FAILURE,Unplanned,CUTTER,WIRE FAILURE,2026-01-05 09:00,2026-01-05 09:20,20\n"
        "1/5/26,K,FAILURE,MECHANICAL FAILURE,Unplanned,CUTTER,BELT,2026-01-05 10:00,2026-01-05 10:05,5\n",
        encoding="utf-8")
    (tmp_path / "a.csv").write_text(head +
        "2/5/26,K,FAILURE,WIRE FAILURE,Unplanned,CUTTER,-,2026-02-05 08:00,2026-02-05 08:04,4\n", encoding="utf-8")
    got = cv.relabels(cv.read_stop_log(tmp_path / "b.csv"), cv.read_stop_log(tmp_path / "a.csv"))
    assert got == [{"location": "CUTTER", "after_stop": "WIRE FAILURE",
                    "before_logged_as": {"MECHANICAL FAILURE": 2}, "before_stops": 2, "before_minutes": 30.0,
                    "after_stops": 1, "after_minutes": 4.0}]
