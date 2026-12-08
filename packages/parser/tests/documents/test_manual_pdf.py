"""parser.documents: PDF text per page (safe, bounded) and rule-based parts tables. Synthetic PDFs only."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from manual_pdfs import HEADER, build_pdf, encrypted, servo_press_manual, with_javascript  # noqa: E402

from parser.core.errors import AppError
from parser.documents import (
    ManualPdfEncrypted, ManualPdfError, ManualPdfTooLarge, PdfPage, canonical_manufacturer, detect_header,
    extract_parts, is_part_number, is_pdf, parse_quantity, read_pdf,
)


@pytest.fixture(scope="module")
def manual():
    return read_pdf(servo_press_manual())


# ---- read_pdf -----------------------------------------------------------------------------

def test_reads_text_per_page_with_one_based_numbers(manual):
    assert manual.page_count == 4 and [p.number for p in manual.pages] == [1, 2, 3, 4]
    assert manual.pages[0].lines[0] == "Model SP-200 Servo Press"
    assert "1756-L61/B" in manual.page(2).text
    assert not manual.truncated and manual.active_content == ()


def test_layout_text_keeps_columns_apart(manual):
    line = next(ln for ln in manual.page(2).lines if "1756-IB16" in ln)
    assert "1756-IB16  " in line and "  Digital input module 16 pt" in line


@pytest.mark.parametrize("data", [b"", b"PK\x03\x04 not a pdf", b"<html>%PDF-</html>"])
def test_rejects_non_pdf(data):
    with pytest.raises(ManualPdfError) as e:
        read_pdf(data)
    assert e.value.code == "PARSER_PDF_INVALID" and isinstance(e.value, AppError)
    assert e.value.details["reason"] == "not_pdf"


def test_rejects_corrupt_pdf_with_a_coded_error():
    with pytest.raises(ManualPdfError) as e:
        read_pdf(b"%PDF-1.7\n" + b"\x00garbage" * 50)
    assert e.value.code == "PARSER_PDF_INVALID"


def test_size_cap():
    with pytest.raises(ManualPdfTooLarge) as e:
        read_pdf(servo_press_manual(), max_bytes=100)
    assert e.value.code == "PARSER_PDF_INVALID" and e.value.details == {
        "reason": "too_large", "max_bytes": 100, "size_bytes": len(servo_press_manual())}


def test_page_cap_marks_truncated():
    doc = read_pdf(servo_press_manual(), max_pages=2)
    assert len(doc.pages) == 2 and doc.page_count == 4 and doc.truncated


def test_password_protected_pdf_is_refused():
    with pytest.raises(ManualPdfEncrypted) as e:
        read_pdf(encrypted(servo_press_manual()))
    assert e.value.code == "PARSER_PDF_INVALID" and e.value.details["reason"] == "encrypted"


def test_owner_password_only_pdf_is_read():
    doc = read_pdf(encrypted(servo_press_manual(), user_password=""))
    assert "1756-L61/B" in doc.page(2).text


def test_javascript_is_reported_and_never_run():
    doc = read_pdf(with_javascript(servo_press_manual()))
    assert "JavaScript" in doc.active_content
    assert "1756-IB16" in doc.page(2).text  # text still extracted; the action is only named


def test_is_pdf_sniff():
    assert is_pdf(servo_press_manual()) and is_pdf(b"\n%PDF-1.4") and not is_pdf(b"%PS-Adobe")


# ---- rules: header, cells -----------------------------------------------------------------

@pytest.mark.parametrize("line,cols", [
    ("Item   Part No.   Description   Qty", ("position", "part_number", "description", "quantity")),
    ("Pos.  Order code  Designation  Manufacturer", ("position", "part_number", "description", "manufacturer")),
    ("Bestell-Nr.   Benennung   Menge", ("part_number", "description", "quantity")),
    ("Cat. No.   Description", ("part_number", "description")),
])
def test_detects_header_columns(line, cols):
    assert detect_header(line) == cols


@pytest.mark.parametrize("line", [
    "Part No. Description Qty",                 # single spaces: one cell, not a table header
    "Description   Qty",                         # no part-number column
    "Part No.   Lorem ipsum   dolor   sit amet",  # mostly not header words
])
def test_rejects_non_headers(line):
    assert detect_header(line) is None


@pytest.mark.parametrize("raw,ok", [
    ("1756-L61/B", True), ("6ES7 315-2AH14-0AB0", True), ("FX3U-32M", True), ("12345", True),
    ("Gripper", False), ("-", False), ("", False), ("A" * 41 + "1", False), ("1756 L61  B", False),
])
def test_part_number_rule(raw, ok):
    assert is_part_number(raw) is ok


@pytest.mark.parametrize("raw,qty", [("2", 2), ("4 pcs", 4), ("1 ea", 1), ("", None), ("-", None), (None, None)])
def test_quantity_rule(raw, qty):
    assert parse_quantity(raw) == qty


@pytest.mark.parametrize("raw", ["two", "1.5", "2-4"])
def test_quantity_rule_rejects(raw):
    with pytest.raises(ValueError):
        parse_quantity(raw)


@pytest.mark.parametrize("raw,full", [
    ("Allen-Bradley", "Rockwell Automation"), ("AB", "Rockwell Automation"), ("Siemens AG", "Siemens"),
    ("MITSUBISHI", "Mitsubishi Electric"), ("Acme  Gears", "Acme Gears"), ("", None), (None, None),
])
def test_manufacturer_full_names(raw, full):
    assert canonical_manufacturer(raw) == full


# ---- rules: tables ------------------------------------------------------------------------

def test_extracts_rows_with_page_line_and_exact_quote(manual):
    res = extract_parts(manual.pages)
    got = [(r.page, r.part_number, r.quantity, r.manufacturer) for r in res.rows]
    assert got == [
        (2, "1756-L61/B", 1, "Rockwell Automation"),
        (2, "1756-IB16", 2, "Rockwell Automation"),
        (2, "6ES7 315-2AH14-0AB0", 1, "Siemens"),
        (2, "SP-200-GRP-01", 4, None),          # blank manufacturer cell
        (3, "FX3U-32M", 1, "Mitsubishi Electric"),
        (3, "LS-4471", 2, None),
    ]
    for r in res.rows:
        assert r.origin == "rule"
        assert manual.page(r.page).line(r.line) == r.quote   # the evidence is the exact line
        assert r.part_number in r.quote
    first = res.rows[0]
    assert (first.catalog_number, first.series, first.description) == ("1756-L61", "B", "ControlLogix controller")
    assert res.rows[2].catalog_number == "6ES7315-2AH14-0AB0"
    assert [(t.page, t.line) for t in res.tables] == [(2, 2), (3, 1)]


def test_running_text_goes_to_candidates_not_rows(manual):
    res = extract_parts(manual.pages)
    assert [(c.page, c.reason) for c in res.candidates] == [(4, "parts_page_text"), (4, "parts_page_text")]
    assert "BLT-5521-A" in res.candidates[0].text
    assert not any("BLT-5521-A" in r.quote for r in res.rows)


def test_table_continues_on_next_page_without_repeated_header():
    pdf = build_pdf([
        ["Spare parts", HEADER, ["1", "1756-IB16", "Input module", "2", "Rockwell"]],
        [["2", "1756-OB16", "Output module", "1", "Rockwell"], "Notes", "End"],
    ])
    rows = extract_parts(read_pdf(pdf).pages).rows
    assert [(r.page, r.part_number) for r in rows] == [(1, "1756-IB16"), (2, "1756-OB16")]


def test_table_does_not_leak_onto_a_page_that_does_not_continue_it():
    pdf = build_pdf([
        ["Spare parts", HEADER, ["1", "1756-IB16", "Input module", "2", "Rockwell"]],
        ["Chapter 10 Troubleshooting", ["2", "1756-OB16", "Output module", "1", "Rockwell"]],
    ])
    res = extract_parts(read_pdf(pdf).pages)
    assert [r.part_number for r in res.rows] == ["1756-IB16"]
    assert res.candidates == []      # page 2 does not mention spare parts: nothing for the AI either


def test_unreadable_rows_inside_a_table_become_candidates():
    pdf = build_pdf([[
        "Spare parts list", HEADER,
        ["1", "1756-IB16", "Input module", "two", "Rockwell"],     # quantity is not a number
        ["2", "Gripper", "Finger set", "1", ""],                  # no part number
        ["3", "LS-4471", "Limit switch", "2", ""],
    ]])
    res = extract_parts(read_pdf(pdf).pages)
    assert [r.part_number for r in res.rows] == ["LS-4471"]
    assert [c.reason for c in res.candidates] == ["unparsed_table_row"]
    assert "1756-IB16" in res.candidates[0].text


def test_duplicate_rows_on_one_page_are_kept_once():
    pdf = build_pdf([["Spare parts", HEADER, ["1", "1756-IB16", "Input", "1", ""],
                      ["7", "1756-IB16", "Input", "1", ""]]])
    assert len(extract_parts(read_pdf(pdf).pages).rows) == 1


def test_candidate_cap():
    lines = ["Spare parts"] + [f"Part ABC-{i:04d} is a wear item" for i in range(30)]
    res = extract_parts(read_pdf(build_pdf([lines])).pages, max_candidates=10)
    assert len(res.candidates) == 10 and res.candidates_truncated


def test_works_on_plain_page_objects_without_pdf():
    page = PdfPage(1, ("Spare parts", "Part No.    Description     Qty", "A-100       Bearing         2"))
    rows = extract_parts([page]).rows
    assert [(r.part_number, r.quantity, r.line) for r in rows] == [("A-100", 2, 3)]
