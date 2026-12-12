"""Brief 171: the stop logs plants really have. One synthetic fixture per shape under tests/fixtures/stoplogs/."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from parser.tables import DataRow, AnyTable, read_pasted
from rules import table_mapping as tm

FIX = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "stoplogs"
MACHINES = ["Filler 1", "Capper"]


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def load(name, *, locale=None, machines=MACHINES):
    t = read_pasted((FIX / name).read_text(encoding="utf-8")).sheet(None)
    p = tm.propose_mapping(t, "stops", machines=machines, locale=locale)
    conv = tm.convert(t, "stops", tm.check_mapping(t.headers, p.as_mapping(), "stops"), locale=locale)
    return t, p, conv


def mins(conv):
    return [(s.source_row, s.minutes, s.end) for s in conv.stops]


# ---- 1. durations ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,first_end,second_end", [
    ("duration_seconds_no_end.csv", utc(2026, 11, 2, 6, 22, 30), utc(2026, 11, 2, 7, 1, 30)),    # 750 s, 90 s
    ("duration_hhmmss_no_end.csv", utc(2026, 11, 2, 6, 22, 30), utc(2026, 11, 2, 7, 1, 30)),     # 00:12:30, 00:01:30
    ("duration_decimal_minutes_no_end.csv", utc(2026, 11, 2, 6, 22, 30), utc(2026, 11, 2, 7, 1, 30)),  # 12.5, 1.5
    ("duration_decimal_hours_no_end.csv", utc(2026, 11, 2, 6, 25), utc(2026, 11, 2, 8, 30)),     # 0.25 h, "1,5" h
])
def test_duration_in_any_unit_gives_the_end_time(name, first_end, second_end):
    _, p, conv = load(name)
    assert not p.missing and not conv.skipped
    first, second, third = conv.stops
    assert (first.end, second.end) == (first_end, second_end)
    assert third.end == utc(2026, 11, 2, 9, 30) and {s.end_rule for s in conv.stops} == {"duration"}


def test_seconds_header_in_brackets_names_the_unit():
    _, _, conv = load("duration_seconds_no_end.csv")
    assert list(conv.duration_units.values())[0].startswith("seconds")


# ---- 2. dates and times ----------------------------------------------------------------------------------------

def test_excel_serial_dates_and_times():
    _, p, conv = load("excel_serial_dates.csv")
    assert [(s.start, s.end) for s in conv.stops] == [
        (utc(2026, 11, 2, 6, 10), utc(2026, 11, 2, 6, 22)), (utc(2026, 11, 2, 8, 0), utc(2026, 11, 2, 9, 0))]
    assert not conv.skipped


def test_excel_serial_numbers_in_real_xlsx_cells():
    t = AnyTable(source="xlsx", sheet="S", header_rows=(1,), headers=["Date", "Start", "End", "Machine"],
                 rows=[DataRow(2, (46328, 0.2569444444, 0.2652777778, "Filler 1")),
                       DataRow(3, (46328.0, 0.5, 0.5208333333, "Capper"))])
    p = tm.propose_mapping(t, "stops", machines=MACHINES)
    conv = tm.convert(t, "stops", tm.check_mapping(t.headers, p.as_mapping(), "stops"))
    assert [(s.start, s.minutes) for s in conv.stops] == [(utc(2026, 11, 2, 6, 10), 12), (utc(2026, 11, 2, 12, 0), 30)]


def test_date_and_time_in_separate_columns_day_first_12_hour_clock():
    t, p, conv = load("split_date_time_dayfirst_12h.csv")      # no locale: 13/11 decides day first
    assert p.date_order == "day_first" and "above 12" in p.date_order_reason
    assert [(s.start, s.end) for s in conv.stops] == [
        (utc(2026, 11, 13, 6, 10), utc(2026, 11, 13, 6, 25)),
        (utc(2026, 11, 13, 23, 50), utc(2026, 11, 14, 0, 20)),     # 11:50 PM to 12:20 AM crosses midnight
        (utc(2026, 11, 14, 13, 5), utc(2026, 11, 14, 13, 35))]
    assert conv.stops[1].end_rule == "next_day" and not conv.skipped


# ---- 3. one row per state change -------------------------------------------------------------------------------

def test_state_changes_are_paired_into_stops():
    t, p, conv = load("state_changes.csv")
    fields = {c.header: c.field for c in p.columns}
    assert fields == {"Timestamp": "start", "Machine": "machine", "State": "state"} and not p.missing
    assert [(s.machine, s.start, s.end, s.minutes, s.end_rule) for s in conv.stops] == [
        ("Filler 1", utc(2026, 11, 2, 6, 10), utc(2026, 11, 2, 6, 25), 15, "state_change"),
        ("Capper", utc(2026, 11, 2, 7, 0), utc(2026, 11, 2, 7, 30), 30, "state_change")]


def test_state_change_rows_that_make_no_stop_are_listed():
    _, _, conv = load("state_changes.csv")
    got = {s.row: s.code for s in conv.skipped}
    assert got == {2: "run_without_stop", 7: "no_end", 8: "repeat_state", 9: "run_without_stop", 10: "unknown_state"}
    assert conv.summary()["data_rows"] == 9 and len(conv.stops) + len(conv.skipped) == 7   # 2 rows ended a stop


def test_state_pairing_is_per_machine_and_ignores_row_order():
    t = read_pasted("Time,Machine,State\n2026-11-02 06:20,A,Running\n2026-11-02 06:10,A,Stopped\n"
                    "2026-11-02 06:12,B,Stopped\n2026-11-02 06:30,B,Running\n").sheet(None)
    p = tm.propose_mapping(t, "stops")
    conv = tm.convert(t, "stops", tm.check_mapping(t.headers, p.as_mapping(), "stops"))
    assert sorted((s.machine, s.minutes) for s in conv.stops) == [("A", 10), ("B", 18)] and not conv.skipped


def test_a_state_column_next_to_an_end_time_does_not_pair():
    t = read_pasted("Start,End,State\n2026-11-02 06:10,2026-11-02 06:20,Stopped\n").sheet(None)
    p = tm.propose_mapping(t, "stops")
    assert {c.header: c.field for c in p.columns}["State"] == "state"
    conv = tm.convert(t, "stops", tm.check_mapping(t.headers, p.as_mapping(), "stops"))
    assert conv.stops[0].minutes == 10 and conv.stops[0].end_rule == "end"


# ---- 4. reason codes and machine codes ----------------------------------------------------------------------------

def test_reason_code_and_reason_text_land_in_their_own_fields():
    _, p, conv = load("reason_code_and_text_machine_code_and_name.csv")
    assert {c.header: c.field for c in p.columns}["Reason Code"] == "fault_code"
    assert {c.header: c.field for c in p.columns}["Reason Text"] == "reason"
    assert [(s.fault_code, s.reason) for s in conv.stops] == [("E102", "Bottle jam"), ("E210", "Cap feeder empty")]


def test_machine_name_is_used_and_machine_code_is_kept_as_a_note():
    _, p, conv = load("reason_code_and_text_machine_code_and_name.csv")
    f = {c.header: (c.field, c.origin) for c in p.columns}
    assert f["Machine Name"] == ("machine", "header") and f["Machine Code"] == (tm.NOTES, "header")
    assert [s.machine for s in conv.stops] == ["Filler 1", "Capper"]
    assert "Machine Code: M-101" in conv.stops[0].notes


def test_machine_given_by_code_only_is_still_the_machine():
    t = read_pasted("Machine Code,Start,End\nM-101,2026-11-02 06:10,2026-11-02 06:20\n").sheet(None)
    p = tm.propose_mapping(t, "stops")
    assert {c.header: c.field for c in p.columns}["Machine Code"] == "machine"


# ---- 5. shift / crew and personal data -------------------------------------------------------------------------------

def test_shift_and_crew_are_context_not_people():
    t = read_pasted("Shift,Crew,Start,End\nA,Blue,2026-11-02 06:10,2026-11-02 06:20\n"
                    "B,Red,2026-11-02 14:10,2026-11-02 14:20\n").sheet(None)
    p = tm.propose_mapping(t, "stops")
    f = {c.header: c.field for c in p.columns}
    assert f["Shift"] == "shift" and not any(c.warnings for c in p.columns)
    conv = tm.convert(t, "stops", tm.check_mapping(t.headers, {**p.as_mapping(), "Crew": tm.NOTES}, "stops"))
    assert conv.stops[0].shift == "A" and "Shift: A" in conv.stops[0].reason_text()


def test_a_column_of_names_triggers_the_remove_personal_data_warning():
    t, p, conv = load("shift_and_person_columns.csv")
    op = next(c for c in p.columns if c.header == "Operator")
    assert tm.PERSONAL_WARNING in op.warnings and "Remove personal data" in op.warnings[0]
    assert op.field == tm.SKIP and "John" not in " ".join(op.samples)         # not imported, samples hidden
    assert not any("John" in (s.notes or "") + (s.reason_text() or "") for s in conv.stops)
    shift = next(c for c in p.columns if c.header == "Shift")
    assert shift.field == "shift" and not shift.warnings


def test_names_in_a_shift_column_are_flagged_not_stored_as_shift():
    t = read_pasted("Crew,Start,End\nJohn Smith,2026-11-02 06:10,2026-11-02 06:20\n"
                    "Maria Garcia,2026-11-02 07:10,2026-11-02 07:20\n").sheet(None)
    p = tm.propose_mapping(t, "stops")
    crew = p.columns[0]
    assert crew.field == tm.SKIP and crew.warnings == (tm.PERSONAL_WARNING,)


@pytest.mark.parametrize("header", ["Technician", "Reported by", "Operador", "Mitarbeiter"])
def test_person_headers_are_flagged_whatever_they_hold(header):
    t = read_pasted(f"{header},Start,End\nE1234,2026-11-02 06:10,2026-11-02 06:20\n").sheet(None)
    assert tm.PERSONAL_WARNING in tm.propose_mapping(t, "stops").columns[0].warnings


def test_reasons_that_look_like_two_words_are_not_names():
    t = read_pasted("Remark,Start,End\nBelt Jam,2026-11-02 06:10,2026-11-02 06:20\n"
                    "Motor Fault,2026-11-02 07:10,2026-11-02 07:20\nSensor Dirty,2026-11-02 08:10,2026-11-02 08:20\n"
                    ).sheet(None)
    assert not tm.propose_mapping(t, "stops").columns[0].warnings


# ---- 6. every row left out is listed ----------------------------------------------------------------------------------

def test_left_out_rows_are_listed_with_their_reason():
    t, _, conv = load("left_out_rows.csv")
    assert {s.row: s.code for s in conv.skipped} == {3: "no_end", 4: "end_before_start", 5: "duplicate_event",
                                                     6: "unreadable_start"}
    assert len(conv.stops) + len(conv.skipped) == conv.data_rows == 6
    summary = conv.summary()
    assert summary["imported"] == 2 and summary["skipped"] == 4
    assert {r["code"]: r["rows"] for r in summary["reasons"]}["no_end"] == [3]


def test_negative_duration_is_listed_not_dropped():
    t = read_pasted("Start,Duration (min)\n2026-11-02 06:10,-5\n2026-11-02 07:10,10\n2026-11-02 08:10,-00:05:00\n"
                    ).sheet(None)
    p = tm.propose_mapping(t, "stops")
    conv = tm.convert(t, "stops", tm.check_mapping(t.headers, p.as_mapping(), "stops"))
    assert [s.row for s in conv.skipped] == [2, 4] and {s.code for s in conv.skipped} == {"negative_duration"}
    assert len(conv.stops) == 1 and conv.stops[0].minutes == 10
    assert "negative" in conv.summary()["reasons"][0]["reason"]


@pytest.mark.parametrize("name", sorted(p.name for p in FIX.glob("*.csv")))
def test_no_fixture_drops_a_row_silently(name):
    t, _, conv = load(name)
    states = name.startswith("state")
    consumed = 2 if states else 0               # Running rows that ended a stop are part of that stop's record
    assert len(conv.stops) + len([s for s in conv.skipped if s.stage == "rules"]) + consumed == len(t.rows)
