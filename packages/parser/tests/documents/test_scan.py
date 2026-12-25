"""Brief 332: a manual that is only pictures is seen as one, and is read with our own OCR (Tesseract).

The layout and crop rules run everywhere with words given by hand; the tests marked ``ocr`` run the real engine
and are skipped only where it is not installed (CI installs it and sets REQUIRE_OCR so they cannot skip)."""
from __future__ import annotations

import io
import os

import pytest
from manual_pdfs import build_pdf, servo_press_manual
from scan_pdfs import PART_ROWS, scan, scanned_manual

from parser.documents import extract_parts, read_pdf
from parser.documents.fault_codes import extract_fault_codes
from parser.documents.scan import (
    LOW_CONFIDENCE, OcrUnavailable, ScanWord, crop_png, layout, ocr_available, page_picture_png, read_scanned_page,
    render_page, scan_pages, token_confidence,
)

ocr = pytest.mark.skipif(not ocr_available() and not os.environ.get("REQUIRE_OCR"), reason="Tesseract not installed")


def test_a_text_manual_has_no_scan_pages():
    assert scan_pages(read_pdf(servo_press_manual())) == []


def test_scan_pages_are_counted_apart_from_text_pages():
    data = scan(build_pdf([["Page one of a synthetic manual with words"], ["Page two of a synthetic manual"],
                           ["Page three of a synthetic manual, also words"]]), text_pages=(2,))
    assert scan_pages(read_pdf(data)) == [1, 3]


def test_layout_keeps_columns_apart_and_words_together():
    def w(text, x, y, conf=0.95):
        return ScanWord(text=text, left=x, top=y, width=20 * len(text), height=30, conf=conf)

    # given out of order, a little skewed, with a table border read as a bar
    words = [w("module", 1060, 208), w("1756-IB16", 300, 203), w("Digital", 900, 205), w("2", 100, 200),
             w("|", 1600, 204), w("Part", 300, 100), w("No.", 400, 100), w("Item", 100, 100),
             w("Description", 900, 102)]
    lines = layout(words)
    assert [ln.text.split() for ln in lines] == [["Item", "Part", "No.", "Description"],
                                                 ["2", "1756-IB16", "Digital", "module"]]
    head, row = (ln.text for ln in lines)
    assert "Part No." in head and "Digital module" in row
    assert abs(head.index("Part") - row.index("1756")) <= 1 and abs(head.index("Desc") - row.index("Digital")) <= 1
    left, top, right, bottom = lines[1].box
    assert (left, top) == (100, 200) and right == 1060 + 120 and bottom == 238


def test_confidence_is_that_of_the_worst_word_of_the_part_number():
    words = [ScanWord("6ES7", 0, 0, 40, 20, 0.99), ScanWord("315-2AH14", 50, 0, 90, 20, 0.41),
             ScanWord("CPU", 300, 0, 30, 20, 0.98)]
    line = layout(words)[0]
    assert token_confidence(line, "6ES7 315-2AH14") == pytest.approx(0.41)
    assert token_confidence(line, "CPU") == pytest.approx(0.98)
    assert 0.41 < LOW_CONFIDENCE


def test_crop_is_a_small_picture_of_the_place():
    from PIL import Image

    image = Image.effect_noise((2400, 3000), 90)
    png = crop_png(image, (100, 500, 2300, 560))
    assert png.startswith(b"\x89PNG") and len(png) <= 40_000
    got = Image.open(io.BytesIO(png))
    assert got.width / got.height > 5


def test_page_picture_and_render_are_bounded():
    from PIL import Image

    data = scanned_manual()
    assert max(render_page(data, 2).size) <= 3600
    assert max(Image.open(io.BytesIO(page_picture_png(data, 2))).size) <= 1400
    with pytest.raises(IndexError):
        render_page(data, 9)


def test_a_missing_engine_is_said_not_guessed():
    with pytest.raises(OcrUnavailable):
        read_scanned_page(scanned_manual(), 1, cmd="no-such-tesseract")


@ocr
def test_real_ocr_reads_the_parts_table_with_page_and_place():
    scanned = read_scanned_page(scanned_manual(), 2)
    rows = extract_parts([scanned.page]).rows
    assert [(r.part_number, r.quantity, r.page) for r in rows] == [(r[1], int(r[3]), 2) for r in PART_ROWS]
    assert rows[0].manufacturer == "Rockwell Automation" and rows[1].manufacturer is None
    line = scanned.lines[rows[0].line - 1]
    assert line.text == rows[0].quote
    assert token_confidence(line, rows[0].part_number) > 0.5
    assert crop_png(scanned.image, line.box).startswith(b"\x89PNG")


@ocr
def test_real_ocr_reads_the_fault_table():
    page = read_scanned_page(scanned_manual(), 3).page
    rows = extract_fault_codes([page]).rows
    assert [(r.code, r.meaning, r.page) for r in rows] == [("E-101", "Overload", 3), ("E-102", "Guard open", 3)]


@ocr
def test_real_ocr_of_a_blank_page_gives_nothing():
    assert read_scanned_page(scanned_manual(), 4).lines == ()


