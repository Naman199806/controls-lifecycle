"""LOI template (brief 135): one page, plain words, non-binding. PDF and DOCX from the same sections."""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date

import pytest
from defusedxml import ElementTree as DET

from reports import (
    LOI_CRITERIA, LOI_FOOTER, LoiCriterion, LoiDoc, LoiTemplateError, loi_email, loi_file_stem, loi_sections,
    render_loi_docx, render_loi_pdf,
)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def doc(**kw) -> LoiDoc:
    base = dict(
        plant_name="Synthetic Foods Plant 3", contact_name="Jordan Lee", contact_title="Plant manager",
        contact_email="jordan@example.test", line_name="Bottling line 2", pilot_start=date(2027, 1, 11),
        criteria=(LoiCriterion("time_to_fix", 20), LoiCriterion("repeat_stops", 15),
                  LoiCriterion("discontinued_parts", 5), LoiCriterion("oee_change", 2.5)),
        price_after_pilot=6000, founder_name="Sam Founder", letter_date=date(2026, 12, 9),
    )
    base.update(kw)
    return LoiDoc(**base)


def text_of(d: LoiDoc) -> str:
    out = []
    for s in loi_sections(d):
        out.append(s.heading)
        out.extend(s.paragraphs)
        out.extend(s.bullets)
    return "\n".join(out)


def test_criteria_list_is_the_four_from_the_brief():
    assert list(LOI_CRITERIA) == ["time_to_fix", "repeat_stops", "discontinued_parts", "oee_change"]
    for c in LOI_CRITERIA.values():
        assert "{target}" in c.sentence and c.max_target > 0


def test_sections_say_everything_the_brief_lists_in_plain_words():
    t = text_of(doc())
    assert "free 30-day pilot" in t and "Bottling line 2" in t and "January 11, 2027" in t
    assert "Time to fix a stop falls by at least 20%" in t
    assert "Repeat stops on the line fall by at least 15%" in t
    assert "At least 5 discontinued parts found" in t
    assert "OEE on the line rises by at least 2.5 points" in t
    assert "consider a paid plan at the published price of $6,000 a year" in t
    assert "no obligation" in t.lower()
    for promise in ("Read-only setup", "security pack", "weekly check-in", "export", "deletion"):
        assert promise.lower() in t.lower(), promise
    assert "never writes to a PLC, MES or CMMS" in t
    assert LOI_FOOTER == "Non-binding letter of intent. Not a contract. Review with your counsel."


def test_no_criteria_yet_says_they_will_be_agreed():
    assert "agree the success criteria before the pilot starts" in text_of(doc(criteria=()))


def test_signature_blocks_for_the_plant_contact_and_the_founder():
    sig = loi_sections(doc())[-1]
    assert sig.signatures == (("For Synthetic Foods Plant 3", "Jordan Lee, Plant manager"),
                              ("For Racklore", "Sam Founder"))


def test_inputs_are_checked():
    with pytest.raises(LoiTemplateError):
        doc(criteria=(LoiCriterion("uptime_magic", 5),))
    with pytest.raises(LoiTemplateError):
        doc(criteria=(LoiCriterion("time_to_fix", 0),))
    with pytest.raises(LoiTemplateError):
        doc(criteria=(LoiCriterion("time_to_fix", 101),))
    with pytest.raises(LoiTemplateError):
        doc(criteria=(LoiCriterion("time_to_fix", 10), LoiCriterion("time_to_fix", 20)))
    with pytest.raises(LoiTemplateError):
        doc(plant_name="  ")
    with pytest.raises(LoiTemplateError):
        doc(price_after_pilot=-1)


def _pages(pdf: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page(?!s)", pdf))


def test_pdf_is_one_page_with_the_footer_even_with_long_values():
    pdf = render_loi_pdf(doc(), compress=False)
    assert pdf.startswith(b"%PDF-") and _pages(pdf) == 1
    assert b"Non-binding letter of intent. Not a contract. Review with your counsel." in pdf
    assert b"Synthetic Foods Plant 3" in pdf
    long = doc(plant_name="P" * 200, line_name="L" * 200, contact_title="T" * 200, contact_name="N" * 200)
    assert _pages(render_loi_pdf(long, compress=False)) == 1


def test_pdf_escapes_markup_in_values():
    pdf = render_loi_pdf(doc(plant_name="A&B <Plant>"), compress=False)
    assert _pages(pdf) == 1 and b"A&B <Plant>" in pdf.replace(b"\\(", b"(").replace(b"\\)", b")")


def test_docx_is_a_valid_word_file_with_the_same_words_and_the_footer():
    raw = render_loi_docx(doc(plant_name="A&B <Plant>"))
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = set(z.namelist())
    assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/footer1.xml",
            "word/_rels/document.xml.rels"} <= names
    body = DET.fromstring(z.read("word/document.xml"))
    words = "".join(t.text or "" for t in body.iter(f"{W}t"))
    assert "A&B <Plant>" in words and "free 30-day pilot" in words and "Time to fix a stop" in words
    assert "Jordan Lee, Plant manager" in words and "Sam Founder" in words
    footer = DET.fromstring(z.read("word/footer1.xml"))
    assert "".join(t.text or "" for t in footer.iter(f"{W}t")) == LOI_FOOTER
    for n in names:                                   # every part parses
        if n.endswith(".xml") or n.endswith(".rels"):
            DET.fromstring(z.read(n))


def test_email_is_prepared_never_sent():
    e = loi_email(doc(), "https://api.example.test/public/loi/abc")
    assert e.to == "jordan@example.test"
    assert "Synthetic Foods Plant 3" in e.subject and "letter of intent" in e.subject.lower()
    assert "https://api.example.test/public/loi/abc" in e.body
    assert "non-binding" in e.body.lower() and "Bottling line 2" in e.body
    assert e.body.rstrip().endswith("Sam Founder")


def test_file_stem_is_safe():
    assert loi_file_stem(doc(plant_name="A&B / Plant 3")) == "LOI-A-B-Plant-3"
    assert loi_file_stem(doc(plant_name="###")) == "LOI-plant"
