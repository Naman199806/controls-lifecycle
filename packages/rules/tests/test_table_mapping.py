"""rules.table_mapping (brief 145): which column is which, and the rows as they will be stored.

Every expectation was worked out by hand from the synthetic fixtures in ``tests/fixtures/tables``
(see ``make_fixtures.py`` there). Line 3 has Filler 1, Capper 2, Labeler 3, Case Packer 4; the Spanish plant's
line has Llenadora 1, Taponadora 2, Etiquetadora 3, Encajonadora 4.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from parser.tables import read_pasted, read_tables
from rules import table_mapping as tm

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "tests" / "fixtures" / "tables"
UTC = timezone.utc
LINE3 = ["Filler 1", "Capper 2", "Labeler 3", "Case Packer 4"]
LINEA3 = ["Llenadora 1", "Taponadora 2", "Etiquetadora 3", "Encajonadora 4"]


def _t(name: str, sheet=None):
    return read_tables((FIX / name).read_bytes(), name).sheet(sheet)


def _fields(p):
    return {c.header: c.field for c in p.columns}


def _run(name, locale="en-US", machines=LINE3, target=None):
    t = _t(name)
    target = target or tm.detect_target(t)[0]
    p = tm.propose_mapping(t, target, machines=machines, locale=locale)
    conv = tm.convert(t, target, tm.check_mapping(t.headers, p.as_mapping(), target), locale=locale,
                      line_name="Line 3")
    return t, p, conv


# ---- target ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,target", [("downtime_merged_headers.xlsx", "stops"), ("sqlserver_stops.csv", "stops"),
                                         ("mes_shift_report_totals.csv", "production"),
                                         ("paradas_linea3_es.csv", "stops")])
def test_detect_target(name, target):
    assert tm.detect_target(_t(name))[0] == target


def test_work_order_headers_detected():
    t = read_pasted("WO #,Asset,Reported,Completed,Problem\n10045,Filler 1,2026-11-02 06:00,2026-11-02 07:00,jam\n")
    assert tm.detect_target(t.sheet(None))[0] == "work_orders"


# ---- Excel downtime sheet, merged headers --------------------------------------------------------------

def test_excel_mapping_by_header_words():
    _, p, _ = _run("downtime_merged_headers.xlsx")
    assert _fields(p) == {"Date": "date", "Machine": "machine", "Stop Start": "start", "Stop End": "end",
                          "Duration": "duration", "Reason": "reason", "Action taken": "action", "Shift": "shift",
                          "Operator": "skip"}
    assert p.unplaced == []        # a column of names is not imported and not sent to the AI (brief 171)
    assert p.missing == ()
    assert all(c.origin == "header" for c in p.columns if c.field)


def test_excel_rows_as_stored():
    _, _, conv = _run("downtime_merged_headers.xlsx")
    s = {r.source_row: r for r in conv.stops}
    assert sorted(s) == [5, 6, 7, 9, 11]
    assert (s[5].start, s[5].end, s[5].minutes) == (datetime(2026, 11, 2, 6, 10, tzinfo=UTC),
                                                    datetime(2026, 11, 2, 6, 40, tzinfo=UTC), 30)
    assert (s[7].end_rule, s[7].minutes) == ("duration", 90)          # no end, "1.5 h"
    assert (s[9].end_rule, s[9].end) == ("next_day", datetime(2026, 11, 5, 0, 25, tzinfo=UTC))
    assert s[9].minutes == 45
    assert s[6].reason_text() == "Cap chute jam · Action: Cleared chute, adjusted guide rail · Shift: A"       # the operator's name is not stored (brief 171)


def test_excel_summary_lists_every_skipped_row():
    _, _, conv = _run("downtime_merged_headers.xlsx")
    got = {e["code"]: e["rows"] for e in conv.summary()["reasons"]}
    assert got == {"above_header": [1], "duplicate": [8], "blank": [12], "totals": [13], "no_end": [10]}
    s = conv.summary()
    assert (s["data_rows"], s["imported"], s["skipped"]) == (6, 5, 5)
    assert s["skipped_columns"] == ["Operator"]       # names: left out by default and listed, never silent


# ---- SQL Server ---------------------------------------------------------------------------------------

def test_sql_server_seconds_nulls_and_machine_names():
    _, p, conv = _run("sqlserver_stops.csv")
    f = _fields(p)
    assert (f["EquipmentName"], f["StartTime"], f["EndTime"], f["DurationSec"], f["StopCode"], f["StopReason"]) == \
        ("machine", "start", "end", "duration", "fault_code", "reason")
    assert f["StopID"] is None and f["EnteredBy"] is None
    assert conv.duration_units == {"DurationSec": "seconds (named in the header)"}
    assert [r.source_row for r in conv.stops] == [2, 3, 4, 5, 7]
    assert {e["code"]: e["rows"] for e in conv.summary()["reasons"]} == {"duplicate": [8], "no_end": [6]}
    m = tm.match_machines([r.machine for r in conv.stops], [(str(i), n) for i, n in enumerate(LINE3)])
    assert m["FILLER_01"].machine == "Filler 1" and m["FILLER_01"].status == "auto"
    assert m["CASEPACKER_04"].machine is None and m["CASEPACKER_04"].status == "review"   # a person settles it


def test_sql_pasted_results_to_text():
    t = read_pasted((FIX / "sqlserver_stops_results.txt").read_text(encoding="utf-8")).sheet(None)
    p = tm.propose_mapping(t, "stops", machines=LINE3, locale="en-US")
    assert p.missing == ()
    conv = tm.convert(t, "stops", tm.check_mapping(t.headers, p.as_mapping(), "stops"), locale="en-US")
    assert len(conv.stops) == 3
    assert [e["code"] for e in conv.summary()["reasons"]] == ["blank", "note", "no_end", "separator"]


# ---- MES report with totals ---------------------------------------------------------------------------

def test_mes_production_counts():
    _, p, conv = _run("mes_shift_report_totals.csv")
    assert _fields(p) == {"Shift Date": "date", "Shift": "shift", "Work Center": "machine", "Shift Start": "start",
                          "Shift End": "end", "Good Count": "good", "Reject Count": "bad"}
    assert [(c.good, c.bad) for c in conv.counts] == [(41250, 310), (41010, 95), (39800, 288), (42100, 250),
                                                       (41900, 120), (40500, 400)]
    assert sum(c.good for c in conv.counts) == 246560                  # equals the report's own Total row
    assert {e["code"]: e["rows"] for e in conv.summary()["reasons"]} == {
        "totals": [7, 12, 13], "above_header": [1, 2], "blank": [8], "note": [14]}
    run = conv.counts[0].as_production_run("Line 3", ideal_cycle_seconds=0.6)
    assert run.planned_minutes == 480 and run.ideal_cycle_seconds == 0.6


def test_production_total_minus_bad_and_rate():
    t = read_pasted("Date,Machine,Total,Rejects,Units per hour\n2026-11-02,Filler 1,1000,10,6000\n").sheet(None)
    p = tm.propose_mapping(t, "production", machines=LINE3)
    assert _fields(p)["Units per hour"] == "ideal_rate_per_hour"
    conv = tm.convert(t, "production", tm.check_mapping(t.headers, p.as_mapping(), "production"))
    c = conv.counts[0]
    assert (c.good, c.bad, c.ideal_cycle_seconds) == (990, 10, 0.6)
    assert (c.end - c.start).days == 1                                 # a date alone is the whole day


# ---- Spanish ------------------------------------------------------------------------------------------

def test_spanish_headers_day_first_and_decimal_commas():
    _, p, conv = _run("paradas_linea3_es.csv", locale="es-MX", machines=LINEA3)
    assert all(c.field for c in p.columns)
    assert "Spanish header 'Fecha inicio' means start" in next(c.reason for c in p.columns if c.header == "Fecha inicio")
    assert p.date_order == "day_first"
    s = {r.source_row: r for r in conv.stops}
    assert s[2].start == datetime(2026, 11, 2, 6, 10, tzinfo=UTC)
    assert (s[3].end_rule, s[3].minutes) == ("duration", 90)          # "1,5 h"
    assert s[4].start == datetime(2026, 11, 13, 14, 0, tzinfo=UTC)
    assert s[5].end == datetime(2026, 11, 4, 0, 25, tzinfo=UTC)
    assert {e["code"]: e["rows"] for e in conv.summary()["reasons"]} == {"no_end": [6]}
    assert s[2].notes == "Observaciones: Se rellenó el tazón"


def test_locale_settles_ambiguous_dates():
    text = "Machine,Start,End\nFiller 1,02/11/2026 06:10,02/11/2026 06:40\n"
    t = read_pasted(text).sheet(None)
    us = tm.convert(t, "stops", {0: "machine", 1: "start", 2: "end"}, locale="en-US").stops[0]
    mx = tm.convert(t, "stops", {0: "machine", 1: "start", 2: "end"}, locale="es-MX").stops[0]
    assert us.start.month == 2 and mx.start.month == 11


# ---- value rules ---------------------------------------------------------------------------------------

def test_value_shapes_place_columns_with_unknown_headers():
    text = ("Equipo X,Cuando,Hasta cuando,Cuanto,Cod\n"
            "Filler 1,2026-11-02 06:10,2026-11-02 06:40,30 min,E-102\n"
            "Capper 2,2026-11-02 09:05,2026-11-02 10:35,1.5 h,J-17\n"
            "Filler 1,2026-11-03 07:00,2026-11-03 07:15,15 min,E-102\n")
    t = read_pasted(text).sheet(None)
    p = tm.propose_mapping(t, "stops", machines=LINE3)
    f = _fields(p)
    assert f == {"Equipo X": "machine", "Cuando": "start", "Hasta cuando": "end", "Cuanto": "duration", "Cod": "fault_code"}
    assert {c.header: c.origin for c in p.columns} == {"Equipo X": "header", "Cuando": "values",
                                                        "Hasta cuando": "header", "Cuanto": "values", "Cod": "values"}
    assert "Spanish header" in p.columns[0].reason


def test_start_date_and_start_time_columns():
    text = "Machine,Start Date,Start Time,End Time\nFiller 1,2026-11-02,06:10,06:40\nCapper 2,2026-11-03,23:50,00:20\n"
    t = read_pasted(text).sheet(None)
    p = tm.propose_mapping(t, "stops", machines=LINE3)
    f = _fields(p)
    assert (f["Start Date"], f["Start Time"], f["End Time"]) == ("date", "start", "end")
    conv = tm.convert(t, "stops", tm.check_mapping(t.headers, p.as_mapping(), "stops"))
    assert [r.minutes for r in conv.stops] == [30, 30]
    assert conv.stops[1].end_rule == "next_day"


def test_shape_warnings_are_shown_not_hidden():
    text = "Machine,Start,End\nFiller 1,soon,later\nCapper 2,whenever,never\n"
    p = tm.propose_mapping(read_pasted(text).sheet(None), "stops", machines=LINE3)
    start = next(c for c in p.columns if c.header == "Start")
    assert start.field == "start" and start.warnings and "0%" in start.warnings[0]


def test_rows_of_another_line_are_skipped():
    text = "Line,Machine,Start,End\nLine 3,Filler 1,2026-11-02 06:10,2026-11-02 06:40\nLine 7,Mixer,2026-11-02 07:00,2026-11-02 07:30\n"
    t = read_pasted(text).sheet(None)
    p = tm.propose_mapping(t, "stops", machines=LINE3)
    conv = tm.convert(t, "stops", tm.check_mapping(t.headers, p.as_mapping(), "stops"), line_name="Line 3")
    assert len(conv.stops) == 1
    assert conv.summary()["reasons"][0]["code"] == "other_line"


def test_duplicate_event_and_too_long_and_end_before_start():
    text = ("Machine,Start,End\nFiller 1,2026-11-02 06:10,2026-11-02 06:40\nFiller 1,2026-11-02 06:10,2026-11-02 06:45\n"
            "Filler 1,2026-11-03 06:10,2026-11-20 06:40\nFiller 1,2026-11-04 06:10,2026-11-04 05:00\n")
    t = read_pasted(text).sheet(None)
    conv = tm.convert(t, "stops", {0: "machine", 1: "start", 2: "end"})
    assert {e["code"]: e["rows"] for e in conv.summary()["reasons"]} == {
        "duplicate_event": [3], "too_long": [4], "end_before_start": [5]}


@pytest.mark.parametrize("v,planned", [("Planned", True), ("Unplanned", False), ("No planificado", False),
                                       ("Programado", True), ("", False), ("whatever", False), ("CIP", True)])
def test_planned(v, planned):
    assert tm.read_planned(v) is planned


# ---- saved mapping -----------------------------------------------------------------------------------------

def test_saved_mapping_is_used_as_is_and_signature_follows_headers():
    t = _t("sqlserver_stops.csv")
    p = tm.propose_mapping(t, "stops", machines=LINE3)
    saved = p.as_mapping() | {"EnteredBy": tm.SKIP}
    again = tm.propose_mapping(t, "stops", saved=saved, saved_reason="confirmed on 2026-11-07")
    assert {c.origin for c in again.columns} == {"saved"}
    assert _fields(again)["EnteredBy"] == tm.SKIP
    assert again.signature == p.signature
    changed = read_pasted((FIX / "sqlserver_stops.csv").read_text().replace("StopReason", "Reason")).sheet(None)
    assert tm.header_signature(changed.headers) != p.signature


def test_signature_ignores_case_and_punctuation():
    assert tm.header_signature(["Start Time", "Machine"]) == tm.header_signature(["START_TIME", "machine:"])


# ---- confirmed mapping checks ------------------------------------------------------------------------------

def test_check_mapping_refuses_gaps_and_twins():
    h = ["Machine", "Start", "End"]
    with pytest.raises(tm.MappingInvalid, match="not confirmed"):
        tm.check_mapping(h, {"Machine": "machine", "Start": "start"}, "stops")
    with pytest.raises(tm.MappingInvalid, match="mapped twice"):
        tm.check_mapping(h, {"Machine": "machine", "Start": "start", "End": "start"}, "stops")
    with pytest.raises(tm.MappingInvalid) as e:
        tm.check_mapping(h, {"Machine": "machine", "Start": "start", "End": "notes"}, "stops")
    assert e.value.missing == ["end or duration"]
    with pytest.raises(tm.MappingInvalid, match="not a field"):
        tm.check_mapping(h, {"Machine": "good", "Start": "start", "End": "end"}, "stops")
    assert tm.check_mapping(h, {"Machine": "skip", "Start": "start", "End": "end"}, "stops") == \
        {0: "skip", 1: "start", 2: "end"}


# ---- work orders ------------------------------------------------------------------------------------------

def test_work_orders_from_any_table():
    text = ("WO #,Asset,Reported,Completed,Problem,Downtime (min),Type,Tech\n"
            "10045,Filler 1,2026-11-02 06:00,2026-11-02 07:00,jam at infeed,45,CM,Ana\n"
            ",Capper 2,2026-11-03 06:00,,low air,,PM,Bo\n")
    t = read_pasted(text).sheet(None)
    p = tm.propose_mapping(t, "work_orders", machines=LINE3)
    assert _fields(p) == {"WO #": "external_id", "Asset": "machine", "Reported": "opened_at", "Completed": "closed_at",
                          "Problem": "description", "Downtime (min)": "downtime", "Type": "type", "Tech": None}
    conv = tm.convert(t, "work_orders", tm.check_mapping(t.headers, p.as_mapping(), "work_orders"))
    a, b = conv.work_orders
    assert (a.external_id, a.downtime_minutes, a.type, a.asset_ref) == ("10045", 45, "corrective", "Filler 1")
    assert a.description == "jam at infeed · Tech: Ana"
    assert b.external_id.startswith("T-") and b.type == "preventive" and b.closed_at is None
    again = tm.convert(t, "work_orders", tm.check_mapping(t.headers, p.as_mapping(), "work_orders"))
    assert again.work_orders[1].external_id == b.external_id            # stable: next week's export updates it


# ---- preview --------------------------------------------------------------------------------------------------

def test_preview_is_the_first_20_rows_as_stored():
    rows = "\n".join(f"Filler 1,2026-11-{d:02d} 06:00,2026-11-{d:02d} 06:30" for d in range(1, 26))
    t = read_pasted("Machine,Start,End\n" + rows).sheet(None)
    conv = tm.convert(t, "stops", {0: "machine", 1: "start", 2: "end"})
    m = tm.match_machines([r.machine for r in conv.stops], [("m1", "Filler 1")])
    pv = tm.preview_rows(conv, machines=m)
    assert len(pv) == 20
    assert pv[0] == {"source_row": 2, "started_at": "2026-11-01T06:00:00Z", "ended_at": "2026-11-01T06:30:00Z",
                     "minutes": 30, "end_rule": "end", "machine_raw": "Filler 1", "machine": "Filler 1",
                     "machine_status": "auto", "fault_code": None, "reason_text": None, "planned": False,
                     "oee_loss": True}


def test_machine_column_found_by_the_line_machine_names():
    text = "Kit,Start,End\nFILLER-01,2026-11-02 06:10,2026-11-02 06:40\ncapper 2,2026-11-02 07:00,2026-11-02 07:20\n"
    p = tm.propose_mapping(read_pasted(text).sheet(None), "stops", machines=LINE3)
    kit = p.columns[0]
    assert (kit.field, kit.origin) == ("machine", "values")
    assert kit.reason.startswith("2 of 2 values match this line's machines")
