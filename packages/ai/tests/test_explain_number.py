"""Explain-this-number wording (brief 262). FakeLLM only; the numbers stay the rule's."""
from __future__ import annotations

import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.explain_number import AI_LABEL, RULE_LABEL, Contributor, NumberFacts, phrase_explanation

FACTS = NumberFacts(
    kpi="downtime_minutes", name="Downtime", value_text="184 min", period="this week", owner="Line 2",
    formula="Unplanned stop minutes; overlapping stops count once", source="rules.kpi",
    inputs=["12 stops"], data_status="Live",
    contributors=[Contributor(label="Filler jam", minutes=80, share_pct=43.5),
                  Contributor(label="Labeler fault", minutes=60, share_pct=32.6)],
    rule_text="Downtime is 184 min this week. Biggest: Filler jam, 80 min.")


def llm(text: str) -> FakeLLM:
    return FakeLLM([LLMResponse(text=json.dumps({"text": text}), model="fake-1", usage=Usage(100, 20))])


def test_ai_wording_kept_when_numbers_come_from_the_facts():
    r = phrase_explanation(llm("Line 2 lost 184 min this week. Filler jam was the biggest part at 80 min."), FACTS)
    assert r.ai_status == "ok" and r.label == AI_LABEL
    assert "80 min" in r.text and r.rule_text == FACTS.rule_text


def test_invented_number_falls_back_to_rule_text():
    r = phrase_explanation(llm("Line 2 lost 190 min this week."), FACTS)
    assert r.ai_status == "invalid_output" and r.label == RULE_LABEL and r.text == FACTS.rule_text


def test_unsafe_sentence_is_removed():
    r = phrase_explanation(llm("Filler jam cost 80 min. You should edit the PLC program to bypass it."), FACTS)
    assert r.ai_status == "ok" and r.dropped == 1 and "bypass" not in r.text.lower()


def test_all_unsafe_means_rule_text():
    r = phrase_explanation(llm("This part is safe to install."), FACTS)
    assert r.text == FACTS.rule_text and r.ai_status == "invalid_output"


def test_no_model_is_the_rule_text_and_makes_no_call():
    r = phrase_explanation(None, FACTS)
    assert r.ai_status == "not_configured" and r.text == FACTS.rule_text


def test_bad_json_is_the_rule_text():
    bad = FakeLLM([LLMResponse(text="not json", model="fake-1"), LLMResponse(text="still not", model="fake-1")])
    assert phrase_explanation(bad, FACTS).ai_status == "invalid_output"


def test_model_sees_facts_not_the_rule_text():
    fake = llm("Line 2 lost 184 min.")
    phrase_explanation(fake, FACTS)
    sent = fake.calls[0]["messages"][0].text
    assert "Filler jam" in sent and "rule_text" not in sent
