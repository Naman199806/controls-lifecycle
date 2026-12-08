"""ai.features.manual_parts on FakeLLM: proposals need a quote found on the cited page. No network."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "parser" / "tests" / "documents"))
from manual_pdfs import servo_press_manual  # noqa: E402

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse
from ai.features.manual_parts import (
    AI_CONFIDENCE_CAP, SYSTEM_PROMPT, propose_manual_parts,
)
from parser.documents import CandidateLine, PdfPage, extract_parts, read_pdf

BELT = "Replace the drive belt (order no. BLT-5521-A, 1 pc) every 2000 hours."
CURTAIN = "The light curtain receiver uses part SICK C4P-EA06030A00 as spare."


@pytest.fixture(scope="module")
def manual():
    doc = read_pdf(servo_press_manual())
    return doc, extract_parts(doc.pages)


def reply(*parts, raw=None):
    return LLMResponse(text=raw if raw is not None else json.dumps({"parts": list(parts)}), model="fake-1")


def part(**over):
    p = {"page": 4, "line": 2, "quote": BELT, "part_number": "BLT-5521-A", "description": "Drive belt",
         "quantity": 1, "manufacturer": None, "confidence": 0.8}
    p.update(over)
    return p


def run(manual, *replies, **kw):
    doc, res = manual
    llm = FakeLLM(list(replies))
    known = {r.key() for r in res.rows}
    return propose_manual_parts(llm, doc.pages, res.candidates, known=known, **kw), llm


def test_keeps_quoted_proposals_with_page_and_exact_line(manual):
    out, llm = run(manual, reply(part(), part(line=3, quote=CURTAIN, part_number="C4P-EA06030A00",
                                              description="Light curtain receiver", quantity=None,
                                              manufacturer="sick", confidence=0.95)))
    assert [(p.page, p.line, p.part_number, p.quantity) for p in out.proposals] == [
        (4, 2, "BLT-5521-A", 1), (4, 3, "C4P-EA06030A00", None)]
    belt, curtain = out.proposals
    assert belt.quote == BELT and belt.origin == "ai" and belt.manufacturer is None
    assert curtain.manufacturer == "SICK"                      # named on the line, full name
    assert curtain.confidence == AI_CONFIDENCE_CAP             # never as certain as a rule row
    assert out.calls == 1 and out.dropped == [] and out.failed_chunks == 0


def test_prompt_carries_locations_and_never_asks_for_compatibility(manual):
    _, llm = run(manual, reply())
    text = llm.calls[0]["messages"][0].text
    assert f"[p4 L2] {BELT}" in text and "[p2" not in text     # only the lines the rules left
    assert "Do NOT say whether a part is compatible" in llm.calls[0]["system"] == SYSTEM_PROMPT


@pytest.mark.parametrize("over,reason", [
    ({"quote": "Replace the timing belt BLT-5521-A"}, "quote not found on the cited page"),
    ({"page": 2}, "quote not found on the cited page"),
    ({"page": 99}, "cited page is not in the manual"),
    ({"part_number": "BLT-9999-Z"}, "part number is not in the quoted line"),
    ({"part_number": "drive belt"}, "part number is missing or not a valid part number"),
    ({"quote": None}, "no quote"),
])
def test_drops_proposals_that_fail_the_checks(manual, over, reason):
    out, _ = run(manual, reply(part(**over)))
    assert out.proposals == [] and [d.reason for d in out.dropped] == [reason]


def test_wrong_line_number_is_corrected_from_the_quote(manual):
    out, _ = run(manual, reply(part(line=1)))
    assert out.proposals[0].line == 2


def test_collapsed_whitespace_quote_still_maps_to_the_exact_line():
    page = PdfPage(3, ("Spare parts", "Seal kit      SK-100      2 pcs"))
    out = propose_manual_parts(FakeLLM([reply(part(page=3, line=2, quote="Seal kit SK-100 2 pcs",
                                                   part_number="SK-100", quantity=2))]),
                               [page], [CandidateLine(3, 2, page.lines[1], "unparsed_table_row")])
    assert out.proposals[0].quote == "Seal kit      SK-100      2 pcs" and out.proposals[0].quantity == 2


def test_unstated_quantity_and_manufacturer_are_dropped(manual):
    out, _ = run(manual, reply(part(quantity=6, manufacturer="Siemens")))
    p = out.proposals[0]
    assert p.quantity is None and p.manufacturer is None


def test_rows_already_read_by_rules_are_not_proposed_again(manual):
    doc, res = manual
    line = doc.page(2).line(4)  # the 1756-IB16 table row
    out, _ = run(manual, reply(part(page=2, line=4, quote=line, part_number="1756-IB16", quantity=2)))
    assert out.proposals == [] and out.dropped[0].reason == "already read from the parts table"


def test_duplicate_proposals_in_one_reply_are_kept_once(manual):
    out, _ = run(manual, reply(part(), part()))
    assert len(out.proposals) == 1


def test_retries_once_on_malformed_reply(manual):
    out, llm = run(manual, reply(raw="not json"), reply(raw="```json\n" + json.dumps({"parts": [part()]}) + "\n```"))
    assert len(out.proposals) == 1 and out.calls == 2 and len(llm.calls) == 2


def test_two_malformed_replies_fail_the_chunk_not_the_run(manual):
    out, _ = run(manual, reply(raw="nope"), reply(raw='{"rows": []}'))
    assert out.proposals == [] and out.failed_chunks == 1 and out.calls == 2


def test_chunks_and_call_budget():
    page = PdfPage(1, tuple(f"Spare item ABC-{i:03d}" for i in range(1, 11)))
    cands = [CandidateLine(1, i, ln, "parts_page_text") for i, ln in enumerate(page.lines, start=1)]
    llm = FakeLLM([reply(), reply()])
    out = propose_manual_parts(llm, [page], cands, max_lines_per_call=3, max_calls=2)
    assert out.calls == 2 and out.skipped_lines == 4
    assert "[p1 L4]" in llm.calls[1]["messages"][0].text and "[p1 L7]" not in llm.calls[1]["messages"][0].text


def test_no_candidates_means_no_calls():
    llm = FakeLLM([])
    out = propose_manual_parts(llm, [], [])
    assert out.calls == 0 and llm.calls == []


def test_bad_limits():
    with pytest.raises(ValueError):
        propose_manual_parts(FakeLLM([]), [], [], max_lines_per_call=0)
