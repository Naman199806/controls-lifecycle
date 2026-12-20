"""Pilot case-study draft and LOI pack (brief 278). Synthetic data only."""
from __future__ import annotations

import io
import re
import zipfile

import pytest
from defusedxml import ElementTree as DET

from reports import PilotProofError, case_study_blocks, loi_pack_blocks, render_case_study_docx, render_case_study_pdf, render_loi_pack_docx, render_loi_pack_pdf
from reports.pilot_proof import QUOTE_BLANK

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def snap(name="Filler 2", minutes=270.0, **kw):
    base = dict(name=name, recovered_minutes=minutes, clean_weeks=6, flagged_weeks=1, baseline_weekly_minutes=105.0,
                confidence_words="Good: 6 clean weeks.", approved_by="Jo Example", approved_role="Plant manager",
                approved_at="2027-03-15T08:00:00+00:00")
    base.update(kw)
    return base


def text(blocks) -> str:
    return "\n".join(f"{b.heading}\n" + "\n".join(b.paragraphs + b.bullets) for b in blocks)


def docx_text(data: bytes) -> str:
    z = zipfile.ZipFile(io.BytesIO(data))
    root = DET.fromstring(z.read("word/document.xml"))
    return "\n".join("".join(t.text or "" for t in p.iter(f"{W}t")) for p in root.iter(f"{W}p"))


def test_only_approved_numbers_and_never_an_empty_study():
    with pytest.raises(PilotProofError) as e:
        case_study_blocks([])
    assert e.value.code == "REPORTS_NO_APPROVED_NUMBERS"
    t = text(case_study_blocks([snap(), snap("Filler 3", 120.5)], plant_name="Synthetic Plant", show_name=True))
    assert "270.0 minutes recovered over 6 clean weeks" in t and "120.5" in t and "391 " not in t
    assert "recovered 390.5 minutes" in t


def test_anonymous_by_default_hides_plant_lines_and_approver():
    t = text(case_study_blocks([snap()], plant_name="Synthetic Plant"))
    assert "Synthetic Plant" not in t and "Filler 2" not in t and "Jo Example" not in t
    assert "A pilot plant" in t and "Line 1" in t and "approved by the plant manager" in t


def test_name_toggle_shows_plant_when_switched_on():
    t = text(case_study_blocks([snap()], plant_name="Synthetic Plant", show_name=True))
    assert "Synthetic Plant: pilot results" in t and "Filler 2" in t and "Jo Example, Plant manager" in t
    assert "Synthetic Plant" not in text(case_study_blocks([snap()], plant_name="Synthetic Plant", show_name=False))
    assert "A pilot plant" in text(case_study_blocks([snap()], plant_name="  ", show_name=True))


def test_quotes_are_blank_and_no_invented_words():
    blocks = case_study_blocks([snap()])
    quotes = [p for b in blocks for p in b.paragraphs if p == QUOTE_BLANK]
    assert len(quotes) == 3
    t = text(blocks)
    assert "“" not in t and '"' not in t.replace('"', "") and "logo" in t.lower()


def test_renders_pdf_and_docx_from_the_same_blocks():
    pdf = render_case_study_pdf([snap()], compress=False)
    assert pdf.startswith(b"%PDF") and b"pilot results" in pdf
    d = docx_text(render_case_study_docx([snap()]))
    assert "A pilot plant: pilot results (draft)" in d and QUOTE_BLANK in d


def test_loi_pack_leaves_commercial_terms_blank_and_names_no_price():
    t = text(loi_pack_blocks(plant_name="Synthetic Plant", lines=["Filler 2"], pilot_start="2027-02-01",
                             criteria=[{"label": "Minutes recovered", "target": "300 per month", "found": "270.0 so far"}]))
    assert "Scope: Filler 2" in t and "target 300 per month; found so far 270.0 so far" in t
    assert not re.search(r"[$€£]\s?\d", t) and "Price: ____" in t and "Term of the agreement: ____" in t
    assert "never writes to a PLC, MES or CMMS" in t


def test_loi_pack_renders_two_pages_and_word():
    pdf = render_loi_pack_pdf(compress=False, plant_name="Synthetic Plant", lines=["Filler 2"])
    assert len(re.findall(rb"/Type /Page\b(?!s)", pdf)) == 2
    d = docx_text(render_loi_pack_docx(plant_name="Synthetic Plant"))
    assert "Letter of intent (template)" in d and "Price: ____" in d


def test_blank_inputs_become_blanks_not_invented_values():
    t = text(loi_pack_blocks())
    assert "Plant: ____" in t and "Scope: ____" in t and "not measured yet" not in t
    assert "Success criteria: agree with the plant manager" in t
