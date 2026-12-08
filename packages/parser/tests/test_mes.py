"""MES / downtime exports (brief 75): CSV and XLSX, kind detection, column mapping, bad rows, matching."""
from __future__ import annotations

import io
from datetime import datetime, timezone
from pathlib import Path

import pytest

from parser.mes import (
    DOWNTIME_FIELDS, PRODUCTION_FIELDS, LineRef, MachineRef, MesMatcher, MesParseError, detect_kind,
    import_mes, preview_mes,
)

FIX = Path(__file__).parent / "fixtures"
UTC = timezone.utc


def dt(*a):
    return datetime(*a, tzinfo=UTC)


# ---- kind detection -----------------------------------------------------------------------

def test_detect_kind_from_headers():
    assert detect_kind(["Start Time", "End Time", "Machine", "Reason"]) == "downtime"
    assert detect_kind(["Date", "Shift", "Line", "Good", "Scrap"]) == "production"
    assert detect_kind(["Begin", "Duration (min)", "Equipment", "Stop code"]) == "downtime"
    assert detect_kind(["Foo", "Bar"]) is None


# ---- downtime -----------------------------------------------------------------------------

def test_downtime_generic_csv_reads_events_and_reports_bad_rows():
    r = import_mes(FIX / "mes_downtime_generic.csv")
    assert (r.kind, r.file_type, r.format) == ("downtime", "csv", "generic")
    assert r.total_rows == 7 and len(r.events) + len(r.rejected) == 7
    first = r.events[0]
    assert (first.start, first.end) == (dt(2026, 11, 30, 6, 40), dt(2026, 11, 30, 7, 5))
    assert first.duration_minutes == 25
    assert (first.machine_ref, first.line_ref, first.reason_code, first.reason_text) == \
        ("Filler PLC cell", "Filler line 1", "JAM", "Bottle jam at infeed")
    assert first.planned is False and first.source_row == 2
    assert r.events[1].planned is True
    reasons = {x.row_number: x.reason for x in r.rejected}
    assert set(reasons) == {5, 6, 8}
    assert "before" in reasons[5]
    assert "start" in reasons[6]
    assert "planned" in reasons[8] and "sometimes" in reasons[8]


def test_downtime_duration_semicolon_day_first_decimal_comma():
    r = import_mes(FIX / "mes_downtime_semicolon.csv")
    assert r.kind == "downtime" and len(r.events) == 3
    e = r.events[0]
    assert e.start == dt(2026, 12, 1, 6, 10) and e.end == dt(2026, 12, 1, 6, 25)
    assert r.events[1].planned is True and r.events[1].reason_code == "CHG"
    assert r.events[2].duration_minutes == 7.5
    assert [x.row_number for x in r.rejected] == [5]
    assert "duration" in r.rejected[0].reason


def test_planned_flag_words():
    rows = ["Start,End,Machine,Type"]
    for i, word in enumerate(["Planned", "planned maintenance", "Unplanned", "Not planned", "Y", "no", "",
                              "Scheduled", "Breakdown"]):
        rows.append(f"2026-12-01 0{i}:00,2026-12-01 0{i}:05,M1,{word}")
    r = import_mes("\n".join(rows) + "\n", kind="downtime")
    assert [e.planned for e in r.events] == [True, True, False, False, True, False, False, True, False]


def test_end_or_duration_required_and_machine_or_line_required():
    with pytest.raises(MesParseError) as e:
        import_mes("Start,Machine,Reason\n2026-12-01 06:00,M1,Jam\n", kind="downtime")
    assert e.value.code == "PARSER_MES_INVALID" and "end" in e.value.message
    with pytest.raises(MesParseError) as e:
        import_mes("Start,End,Reason\n2026-12-01 06:00,2026-12-01 07:00,Jam\n", kind="downtime")
    assert "machine" in e.value.message


def test_overlong_event_is_rejected():
    r = import_mes("Start,End,Machine\n2026-01-01 00:00,2026-03-01 00:00,M1\n", kind="downtime")
    assert not r.events and "longer than" in r.rejected[0].reason


def test_column_map_overrides_and_unknown_headers_need_mapping():
    text = "When,Until,Asset no,Why\n2026-12-01 06:00,2026-12-01 06:30,PRS-1,Jam\n"
    with pytest.raises(MesParseError) as e:
        import_mes(text)
    assert "headers" in e.value.details
    r = import_mes(text, kind="downtime",
                   column_map={"start": "When", "end": "Until", "machine_ref": "Asset no", "reason_text": "Why"})
    assert r.events[0].machine_ref == "PRS-1" and r.column_map["start"] == "When"
    with pytest.raises(MesParseError):
        import_mes(text, kind="downtime", column_map={"nonsense": "When"})
    with pytest.raises(MesParseError):
        import_mes(text, kind="downtime", column_map={"start": "Missing column"})


def test_day_first_auto_detected_from_unambiguous_dates():
    text = ("Start,End,Machine\n"
            "05/12/2026 06:00,05/12/2026 06:30,M1\n"
            "25/12/2026 06:00,25/12/2026 06:30,M1\n")
    r = import_mes(text, kind="downtime")
    assert r.day_first is True
    assert r.events[0].start == dt(2026, 12, 5, 6, 0)
    r = import_mes(text.replace("25/12", "12/25").replace("05/12", "12/05"), kind="downtime")
    assert r.day_first is False and r.events[0].start == dt(2026, 12, 5, 6, 0)


def test_unknown_kind_and_empty_files():
    with pytest.raises(MesParseError):
        import_mes("Start,End,Machine\n", kind="quality")
    with pytest.raises(MesParseError):
        import_mes(b"")
    with pytest.raises(MesParseError) as e:
        import_mes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest")
    assert ".xls" in e.value.message


def test_row_limit():
    rows = "\n".join(f"2026-12-01 06:{i % 60:02d},2026-12-01 07:00,M{i}" for i in range(11))
    with pytest.raises(MesParseError) as e:
        import_mes("Start,End,Machine\n" + rows, kind="downtime", max_rows=10)
    assert e.value.details["max_rows"] == 10


# ---- production ---------------------------------------------------------------------------

def test_production_generic_csv_shift_times_and_night_shift():
    r = import_mes(FIX / "mes_production_generic.csv")
    assert r.kind == "production" and len(r.runs) == 3
    a, b, c = r.runs
    assert (a.shift, a.line_ref, a.start, a.end) == ("A", "Filler line 1", dt(2026, 11, 30, 6), dt(2026, 11, 30, 14))
    assert (a.good, a.scrap, a.total, a.ideal_cycle_seconds) == (7600, 150, 7750, 3.0)
    assert c.start == dt(2026, 11, 30, 22) and c.end == dt(2026, 12, 1, 6)  # crosses midnight
    assert a.planned_minutes == 480
    reasons = {x.row_number: x.reason for x in r.rejected}
    assert set(reasons) == {5, 6}
    assert "negative" in reasons[5] and "ideal cycle" in reasons[6]


def test_production_rate_total_and_planned_minutes():
    r = import_mes(FIX / "mes_production_rate.csv")
    assert r.kind == "production" and not r.rejected
    run = r.runs[0]
    assert (run.machine_ref, run.shift, run.good, run.scrap) == ("Cap press", "Day", 2350, 50)
    assert run.ideal_cycle_seconds == 10.0
    assert run.start == dt(2026, 12, 1) and run.end == dt(2026, 12, 1, 8)


def test_production_rows_need_a_shift_length_and_consistent_counts():
    text = ("Date,Line,Good,Total,Ideal cycle time\n"
            "2026-12-01,L1,100,90,2\n"
            "2026-12-01,L1,100,120,2\n")
    r = import_mes(text, kind="production")
    assert not r.runs
    assert "shift" in r.rejected[0].reason or "total" in r.rejected[0].reason
    text = ("Date,Line,Shift minutes,Good,Total,Ideal cycle time\n"
            "2026-12-01,L1,480,100,90,2\n"
            "2026-12-01,L1,480,100,120,2\n"
            "2026-12-01,L1,480,100,120,2\n")
    r = import_mes(text, kind="production")
    assert len(r.runs) == 1 and r.runs[0].scrap == 20
    reasons = [x.reason for x in r.rejected]
    assert "total" in reasons[0] and "duplicate" in reasons[1]


def test_production_fields_are_documented():
    assert {"good", "scrap", "ideal_cycle_seconds", "shift"} <= set(PRODUCTION_FIELDS)
    assert {"start", "end", "reason_code", "planned"} <= set(DOWNTIME_FIELDS)


# ---- xlsx ---------------------------------------------------------------------------------

def _xlsx(rows) -> bytes:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_xlsx_downtime_with_real_datetimes():
    data = _xlsx([["Start Time", "End Time", "Machine", "Reason Code", "Planned"],
                  [datetime(2026, 12, 1, 6, 0), datetime(2026, 12, 1, 6, 45), "Filler PLC cell", "JAM", "No"],
                  [None, None, None, None, None],
                  ["bad", datetime(2026, 12, 1, 7, 0), "Filler PLC cell", "JAM", "No"]])
    r = import_mes(data)
    assert (r.kind, r.file_type) == ("downtime", "xlsx")
    assert r.events[0].duration_minutes == 45 and r.events[0].start == dt(2026, 12, 1, 6)
    assert [x.row_number for x in r.rejected] == [4]


def test_xlsx_production():
    data = _xlsx([["Date", "Shift", "Line", "Shift minutes", "Good", "Scrap", "Ideal cycle time (s)"],
                  [datetime(2026, 12, 1), "A", "Filler line 1", 480, 7000, 100, 3.5]])
    r = import_mes(data)
    assert r.kind == "production" and r.runs[0].ideal_cycle_seconds == 3.5 and r.runs[0].good == 7000


def test_preview_returns_headers_and_rows():
    headers, rows = preview_mes(FIX / "mes_downtime_generic.csv", 3)
    assert headers[0] == "Start Time" and len(rows) == 3 and rows[0]["row_number"] == 2


# ---- matching -----------------------------------------------------------------------------

MACHINES = [
    MachineRef(id="m-filler", name="Filler PLC cell", external_id="FIL-100", line_id="l-1"),
    MachineRef(id="m-press", name="Cap press", external_id="CAP-PRESS-01", line_id="l-1"),
    MachineRef(id="m-robot", name="Palletizing robot", external_id=None, line_id="l-1"),
    MachineRef(id="m-wrap", name="Case wrapper", external_id=None, line_id="l-2"),
]
LINES = [LineRef(id="l-1", name="Filler line 1"), LineRef(id="l-2", name="Packaging line 2")]


def test_matcher_by_name_external_id_and_line():
    m = MesMatcher(MACHINES, LINES)
    hit = m.match("Filler PLC cell", None)
    assert (hit.machine_id, hit.line_id, hit.method) == ("m-filler", "l-1", "exact")
    hit = m.match("cap-press-01", "Filler line 1")
    assert (hit.machine_id, hit.method) == ("m-press", "external_id")
    hit = m.match("FIL 100", None)
    assert hit.machine_id == "m-filler"
    hit = m.match("palletizing robot 1", None)
    assert hit.machine_id is None  # token overlap below threshold: not guessed
    hit = m.match(None, "FILLER LINE 1")
    assert (hit.machine_id, hit.line_id, hit.method) == (None, "l-1", "line")
    hit = m.match("Bakery oven", "Line 9")
    assert not hit.matched and "Bakery oven" in hit.reason
    hit = m.match("Case wrapper", "Filler line 1")
    assert hit.machine_id == "m-wrap" and hit.line_id == "l-2" and "line" in hit.reason
