"""Roadmap executive summary (brief 99): the AI writes one paragraph citing the numbers it was given.
Fixed post-checks drop a paragraph with an uncited or invented number or a safety/compatibility claim. FakeLLM only."""
from __future__ import annotations

import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.roadmap_summary import FEATURE, LABEL, Fact, summarize

FACTS = [
    Fact("F1", "Risk now (points)", "466"),
    Fact("F2", "Risk at end of 2029 (points)", "36"),
    Fact("F3", "Total spend, high end", "54,500"),
    Fact("F4", "Spend in 2027, high end", "14,500"),
    Fact("F5", "Packages funded", "3"),
    Fact("F6", "Years", "2027 to 2029"),
]


def reply(paragraph, cites, model="fake-model-1"):
    return LLMResponse(text=json.dumps({"paragraph": paragraph, "cites": cites}), model=model, usage=Usage(400, 90))


def test_keeps_a_paragraph_whose_numbers_all_come_from_cited_facts():
    llm = FakeLLM([reply("Migrating 3 packages from 2027 to 2029 for up to 54,500 cuts line risk from 466 to 36 "
                         "points; 14,500 of it is spent in 2027.", ["F1", "F2", "F3", "F4", "F5", "F6"])])
    out = summarize(llm, FACTS, scope="Filler line 1")
    assert out.ai_status == "ok" and out.text.startswith("Migrating 3 packages")
    assert [f.id for f in out.cites] == ["F1", "F2", "F3", "F4", "F5", "F6"]
    assert out.model == "fake-model-1" and out.usage.input_tokens == 400
    prompt = llm.calls[0]["messages"][0].text
    assert "[F3] Total spend, high end: 54,500" in prompt and "Filler line 1" in prompt
    assert FEATURE == "roadmap_summary" and "AI suggestion" in LABEL


def test_drops_a_paragraph_with_an_invented_or_uncited_number():
    out = summarize(FakeLLM([reply("Spend 60,000 to cut risk from 466.", ["F1"])]), FACTS, scope="Line")
    assert out.ai_status == "failed" and out.text is None and "60,000" in out.message
    out = summarize(FakeLLM([reply("Risk falls to 36 points.", ["F1"])]), FACTS, scope="Line")   # 36 is F2, not cited
    assert out.ai_status == "failed" and "36" in out.message


def test_drops_unknown_cites_and_safety_claims():
    out = summarize(FakeLLM([reply("Risk now is 466.", ["F9"])]), FACTS, scope="Line")
    assert out.ai_status == "failed"
    out = summarize(FakeLLM([reply("The successors are compatible and safe to install; risk now 466.", ["F1"])]),
                    FACTS, scope="Line")
    assert out.ai_status == "failed" and "compatib" in out.message


def test_not_configured_and_bad_replies_degrade():
    assert summarize(None, FACTS, scope="Line").ai_status == "not_configured"
    out = summarize(FakeLLM([LLMResponse(text="not json", model="m")]), FACTS, scope="Line")
    assert out.ai_status == "failed" and out.text is None

    class Boom:
        def complete(self, *a, **k):
            raise TimeoutError("provider down")

    assert summarize(Boom(), FACTS, scope="Line").ai_status == "failed"
