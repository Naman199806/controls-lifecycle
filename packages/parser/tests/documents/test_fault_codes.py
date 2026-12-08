"""parser.documents.fault_codes: alarm / fault tables by fixed rules. Synthetic PDFs and pages only."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from fault_pdfs import sp200_fault_manual  # noqa: E402

from parser.documents import PdfPage, read_pdf
from parser.documents.fault_codes import (
    MAX_CANDIDATES, detect_fault_header, extract_fault_codes, is_fault_code, normalize_fault_code, split_causes,
)


@pytest.fixture(scope="module")
def result():
    return extract_fault_codes(read_pdf(sp200_fault_manual()).pages)


def by_code(res):
    return {r.code: r for r in res.rows}


# ---- codes -------------------------------------------------------------------------------

@pytest.mark.parametrize("raw", ["E-101", "F30001", "AL.16", "Err 21", "0x1A3F", "16", "A5", "W-07", "ALM 016"])
def test_fault_code_shapes(raw):
    assert is_fault_code(raw)


@pytest.mark.parametrize("raw", ["", "Overcurrent", "E-", "check the cable", "E-101 E-102", "X" * 20 + "1",
                                 "-12", "12.5 bar"])
def test_not_fault_codes(raw):
    assert not is_fault_code(raw)


@pytest.mark.parametrize("raw,key", [("E-101", "E101"), ("e 101", "E101"), ("AL.016", "AL16"), ("F30001", "F30001"),
                                     ("Err 0021", "ERR21"), ("0x1A", "0X1A"), ("000", "0"), (" W-07 ", "W7")])
def test_normalize_fault_code(raw, key):
    assert normalize_fault_code(raw) == key


def test_split_causes():
    assert split_causes("Loose encoder plug; noise") == ("Loose encoder plug", "noise")
    assert split_causes("• Cable damaged • Motor wet") == ("Cable damaged", "Motor wet")
    assert split_causes("") == ()
    assert split_causes(None) == ()


# ---- headers -----------------------------------------------------------------------------

@pytest.mark.parametrize("line,cols", [
    ("Code    Meaning    Possible cause    Remedy", ("code", "meaning", "cause", "remedy")),
    ("Alarm No.   Alarm text   Corrective action", ("code", "meaning", "remedy")),
    ("Fault code   Description   Cause   Action", ("code", "meaning", "cause", "remedy")),
    ("Error   Cause   Countermeasure", ("code", "cause", "remedy")),
])
def test_detects_fault_headers(line, cols):
    assert detect_fault_header(line) == cols


@pytest.mark.parametrize("line", [
    "Item   Part No.   Description   Qty   Mfr",       # a parts table, not faults
    "Code   Something   Else   Entirely",              # mostly unknown words
    "Meaning   Remedy",                                # no code column
    "Code",
])
def test_refuses_other_lines(line):
    assert detect_fault_header(line) is None


# ---- tables ------------------------------------------------------------------------------

def test_reads_every_row_with_page_line_and_quote(result):
    rows = by_code(result)
    assert sorted(rows) == ["E-101", "E-102", "E-205", "E-310", "E-411"]
    r = rows["E-102"]
    assert (r.meaning, r.causes, r.remedy, r.page) == ("Encoder lost", ("Loose encoder plug", "noise"),
                                                       "Reseat encoder plug X5", 2)
    assert r.code_key == "E102" and r.origin == "rule"
    assert "E-102" in r.quote and "Reseat encoder plug X5" in r.quote
    page = read_pdf(sp200_fault_manual()).page(2)
    assert page.line(r.line) == r.quote


def test_wrapped_lines_join_the_row_above_and_stay_in_the_quote(result):
    r = by_code(result)["E-101"]
    assert r.remedy == "Check motor cable insulation and connector X3."
    assert r.line_end == r.line + 1
    assert r.quote.splitlines()[1].strip() == "and connector X3."


def test_table_continues_on_the_next_page(result):
    rows = by_code(result)
    assert rows["E-310"].page == 3 and rows["E-411"].remedy == "Replace resistor R-BR-750"
    assert [t.page for t in result.tables] == [2, 3]


def test_running_text_on_fault_pages_becomes_candidates(result):
    texts = [c.text for c in result.candidates]
    assert any(t.startswith("W-07 Lubrication due") for t in texts)
    assert any(t.startswith("W-09 Light curtain muted") for t in texts)
    assert all(c.reason in ("fault_page_text", "unparsed_table_row") for c in result.candidates)
    assert not any("RESET key" in t for t in texts)            # no code-like token: not a candidate
    assert not any(c.page == 4 for c in result.candidates)      # the parts page is not a fault page


def page(n, *lines):
    return PdfPage(number=n, lines=tuple(lines))


def test_duplicate_codes_on_one_page_are_read_once():
    p = page(1, "Code   Meaning   Remedy", "E1     Stop       Reset", "E1     Stop       Reset")
    assert len(extract_fault_codes([p]).rows) == 1


def test_unreadable_table_rows_are_candidates_not_guesses():
    p = page(1, "Code   Meaning   Remedy",
             "E1     Overload   Reset breaker",
             "E2 Overtemp see chapter 5 for the cooling check")      # columns merged: not read
    res = extract_fault_codes([p])
    assert [r.code for r in res.rows] == ["E1"]
    assert [(c.line, c.reason) for c in res.candidates] == [(3, "unparsed_table_row")]


def test_table_closes_after_unrelated_lines():
    p = page(1, "Code   Meaning   Remedy", "E1     Stop       Reset",
             "Safety", "Read all of chapter 2.", "Wear gloves.", "E9     Late       Late row")
    assert [r.code for r in extract_fault_codes([p]).rows] == ["E1"]


def test_rows_need_a_meaning_cause_or_remedy():
    p = page(1, "Code   Meaning   Remedy", "E1", "E2     Low oil")
    assert [r.code for r in extract_fault_codes([p]).rows] == ["E2"]


def test_candidates_are_bounded():
    lines = ["Fault list"] + [f"F{i:03d} something went wrong number {i}" for i in range(MAX_CANDIDATES + 20)]
    res = extract_fault_codes([page(1, *lines)])
    assert len(res.candidates) == MAX_CANDIDATES and res.candidates_truncated


def test_no_fault_tables_in_a_parts_manual():
    sys.path.insert(0, str(Path(__file__).parent))
    from manual_pdfs import servo_press_manual

    res = extract_fault_codes(read_pdf(servo_press_manual()).pages)
    assert res.rows == [] and res.tables == []
