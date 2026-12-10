"""Any table read as it is (brief 145): headers in several languages, merged header rows, totals rows, blank
lines, duplicates, SQL results saved or pasted, every sheet of a workbook. Nothing hidden: each skipped row
has a code and a reason.

Fixtures: ``tests/fixtures/tables`` at the repo root (synthetic, written by ``make_fixtures.py``). Every
expected value below was checked by hand against the file.
"""
from __future__ import annotations

import io
from datetime import datetime, time
from pathlib import Path

import pytest

from parser.tables import (
    MAX_BYTES, SKIP_REASONS, TableLimitError, TableParseError, concept_of, fold_header, read_pasted, read_tables,
)

ROOT = Path(__file__).resolve().parents[4]
FIX = ROOT / "tests" / "fixtures" / "tables"


def _read(name: str):
    return read_tables((FIX / name).read_bytes(), name)


def _skips(t):
    return [(s.row, s.code) for s in t.skipped]


# ---- Excel downtime sheet with merged headers --------------------------------------------------------

def test_excel_merged_two_row_header_is_combined():
    f = _read("downtime_merged_headers.xlsx")
    assert f.file_type == "xlsx"
    t = f.sheet(None)                                      # the sheet with the most data rows
    assert t.sheet == "Line 3 stops"
    assert t.header_rows == (3, 4)
    assert t.merged_header
    assert t.headers == ["Date", "Machine", "Stop Start", "Stop End", "Duration", "Reason", "Action taken",
                         "Shift", "Operator"]
    assert t.merged_cells > 0


def test_excel_rows_kept_and_skipped_with_reasons():
    t = _read("downtime_merged_headers.xlsx").sheet("Line 3 stops")
    assert [r.source_row for r in t.rows] == [5, 6, 7, 9, 10, 11]
    assert _skips(t) == [(1, "above_header"), (8, "duplicate"), (12, "blank"), (13, "totals")]
    dup = next(s for s in t.skipped if s.code == "duplicate")
    assert dup.reason == "the same values as an earlier row (same as row 6)"
    first = t.rows[0].cells
    assert first[0] == datetime(2026, 11, 2) and first[2] == time(6, 10) and first[4] == "30 min"


def test_excel_every_sheet_is_offered_and_sheets_without_a_table_are_listed():
    f = _read("downtime_merged_headers.xlsx")
    assert [t.sheet for t in f.tables] == ["Line 3 stops", "By machine"]
    assert f.unreadable_sheets == [("Notes", "no header row with data under it")]
    assert f.sheet("By machine").headers == ["Machine", "Stops", "Minutes"]
    with pytest.raises(TableParseError) as e:
        f.sheet("Nope")
    assert e.value.code == "PARSER_MES_INVALID"


# ---- SQL Server ---------------------------------------------------------------------------------------

def test_sql_server_csv_export():
    t = _read("sqlserver_stops.csv").sheet(None)
    assert t.source == "csv" and t.layout == "comma" and t.header_rows == (1,)
    assert t.headers[:5] == ["StopID", "EquipmentName", "StartTime", "EndTime", "DurationSec"]
    assert len(t.rows) == 6
    assert _skips(t) == [(8, "duplicate")]
    open_stop = next(r for r in t.rows if r.source_row == 6)
    assert open_stop.cells[3] == "NULL"                    # kept as written; the value readers treat it as empty


def test_sql_server_results_to_text_pasted():
    t = read_pasted((FIX / "sqlserver_stops_results.txt").read_text(encoding="utf-8")).sheet(None)
    assert t.source == "text" and t.layout == "fixed width"
    assert t.headers == ["StopID", "EquipmentName", "StartTime", "EndTime", "StopCode", "StopReason"]
    assert [r.cells[1] for r in t.rows] == ["FILLER_01", "CAPPER_02", "LABELER_03", "FILLER_01"]
    assert _skips(t) == [(2, "separator"), (7, "blank"), (8, "note"), (9, "blank"), (10, "note")]
    assert t.skipped[2].detail == "(4 rows affected)"


def test_pasted_grid_copy_is_tab_separated():
    text = "EquipmentName\tStartTime\tEndTime\tStopReason\nFILLER_01\t2026-11-02 06:10\t2026-11-02 06:40\tLow level\n"
    t = read_pasted(text).sheet(None)
    assert t.layout == "tab" and t.headers == ["EquipmentName", "StartTime", "EndTime", "StopReason"]
    assert t.rows[0].cells == ("FILLER_01", "2026-11-02 06:10", "2026-11-02 06:40", "Low level")


def test_psql_table_with_borders():
    text = (" machine  | started_at          | reason\n"
            "----------+---------------------+---------\n"
            " Filler 1 | 2026-11-02 06:10:00 | jam\n"
            " Capper 2 | 2026-11-02 07:00:00 | low air\n"
            "(2 rows)\n")
    t = read_pasted(text).sheet(None)
    assert t.headers == ["machine", "started_at", "reason"]
    assert [r.cells[0] for r in t.rows] == ["Filler 1", "Capper 2"]
    assert [s.code for s in t.skipped] == ["separator", "note"]


def test_utf16_csv_from_ssms():
    data = "Machine,Start,End\r\nFiller 1,2026-11-02 06:10,2026-11-02 06:40\r\n".encode("utf-16")
    t = read_tables(data, "export.csv").sheet(None)
    assert t.encoding == "utf-16" and t.rows[0].cells[0] == "Filler 1"


# ---- MES report with totals ---------------------------------------------------------------------------

def test_mes_report_totals_and_titles_are_skipped_and_counted():
    t = _read("mes_shift_report_totals.csv").sheet(None)
    assert t.header_rows == (3,)
    assert t.headers == ["Shift Date", "Shift", "Work Center", "Shift Start", "Shift End", "Good Count",
                         "Reject Count"]
    assert [r.source_row for r in t.rows] == [4, 5, 6, 9, 10, 11]
    assert _skips(t) == [(1, "above_header"), (2, "above_header"), (7, "totals"), (8, "blank"), (12, "totals"),
                         (13, "totals"), (14, "note")]
    assert [s.detail for s in t.skipped if s.code == "totals"] == ["Subtotal 2026-11-02", "Subtotal 2026-11-03",
                                                                   "Total"]


def test_a_reason_starting_with_total_is_not_a_totals_row():
    text = "Machine,Start,Reason\nFiller 1,2026-11-02 06:10,Total loss of air\nFiller 1,2026-11-03 06:10,jam\n"
    t = read_tables(text.encode(), "x.csv").sheet(None)
    assert len(t.rows) == 2 and t.skipped == []


# ---- Spanish ------------------------------------------------------------------------------------------

def test_spanish_semicolon_windows_1252():
    t = _read("paradas_linea3_es.csv").sheet(None)
    assert t.layout == "semicolon" and t.encoding == "cp1252"
    assert t.headers == ["Fecha inicio", "Fecha fin", "Máquina", "Código de falla", "Motivo", "Duración", "Turno",
                         "Observaciones"]
    assert len(t.rows) == 5 and t.skipped == []


@pytest.mark.parametrize("header,concept,lang", [
    ("Fecha inicio", "start", "es"), ("Fecha fin", "end", "es"), ("Máquina", "machine", "es"),
    ("Código de falla", "fault_code", "es"), ("Duración", "duration", "es"), ("Turno", "shift", "es"),
    ("Störungscode", "fault_code", "de"), ("Maßnahme", "action", "de"), ("Durée", "duration", "fr"),
    ("StartTime", "start", "en"), ("Work Center", "machine", "en"), ("Good Count", "good", "en"),
    ("Downtime (hrs)", "duration", "en"),
])
def test_header_words_in_several_languages(header, concept, lang):
    got = concept_of(header)
    assert got is not None and got[0] == concept and got[1] == lang


def test_fold_header():
    assert fold_header("Fecha de Início:") == "fechadeinicio"
    assert fold_header("MAßNAHME") == "massnahme"


# ---- limits and refusals -------------------------------------------------------------------------------

def test_header_in_an_unknown_language_still_found_by_shape():
    text = "Masin,Algus,Pohjus\nTaitja 1,2026-11-02 06:10,ummistus\nKorkija 2,2026-11-02 07:00,ohk\n"
    t = read_tables(text.encode(), "et.csv").sheet(None)
    assert t.headers == ["Masin", "Algus", "Pohjus"] and len(t.rows) == 2


def test_no_header_is_refused_with_a_code():
    with pytest.raises(TableParseError) as e:
        read_tables(b"1,2,3\n4,5,6\n", "numbers.csv")
    assert e.value.code == "PARSER_MES_INVALID"


def test_empty_and_old_xls_and_too_large():
    with pytest.raises(TableParseError):
        read_tables(b"  \n", "empty.csv")
    with pytest.raises(TableParseError, match="old .xls"):
        read_tables(b"\xd0\xcf\x11\xe0" + b"\0" * 100, "old.xls")
    with pytest.raises(TableLimitError) as e:
        read_tables(b"a" * (MAX_BYTES + 1), "big.csv")
    assert e.value.details["limit_bytes"] == MAX_BYTES


def test_damaged_xlsx_is_refused():
    with pytest.raises(TableParseError, match="could not be opened"):
        read_tables(b"PK\x03\x04 not really a zip", "bad.xlsx")


def test_formulas_are_read_as_saved_values_never_run():
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Machine", "Start", "Minutes"])
    ws.append(["Filler 1", datetime(2026, 11, 2, 6, 10), "=1+1"])
    buf = io.BytesIO()
    wb.save(buf)
    t = read_tables(buf.getvalue(), "f.xlsx").sheet(None)
    assert t.rows[0].cells[2] is None        # never computed by us; openpyxl has no cached value to give


def test_every_skip_code_has_a_reason():
    assert set(SKIP_REASONS) == {"above_header", "blank", "note", "separator", "repeated_header", "totals",
                                 "duplicate"}


def test_repeated_header_from_a_page_break():
    text = "Machine,Start,Reason\nFiller 1,2026-11-02 06:10,jam\nMachine,Start,Reason\nCapper 2,2026-11-02 07:00,air\n"
    t = read_tables(text.encode(), "x.csv").sheet(None)
    assert [s.code for s in t.skipped] == ["repeated_header"] and len(t.rows) == 2
