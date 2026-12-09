"""Reference story wording (brief 119): the AI words a one-page story from confirmed pilot results only.
Fixed post-checks drop a draft with a number no confirmed fact carries, an invented quote, a plant name or a
safety/compatibility claim. FakeLLM only, no network."""
from __future__ import annotations

import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.case_study import FEATURE, LABEL, Fact, check, draft, facts_from_metrics, fallback

METRICS = [
    {"key": "result:r1", "label": "Found 14 discontinued parts with no spare", "value": 14, "unit": "parts",
     "source": "pilot_result:r1", "evidence": ["device:abc"]},
    {"key": "criterion:stop_hours_avoided", "label": "Avoids at least 4 hours of unplanned stop, confirmed by the plant",
     "value": 6, "unit": "hours", "target": 4, "met": True, "source": "pilot_criteria:stop_hours_avoided",
     "evidence": ["pilot_result:r2"]},
    {"key": "plan:days", "label": "Pilot length", "value": 30, "unit": "days", "source": "plan:p1", "evidence": []},
]
GOALS = ["Find parts with no spare before they stop the line"]


def reply(title, problem, found, cites, model="fake-model-1"):
    return LLMResponse(text=json.dumps({"title": title, "problem": problem, "found": found, "cites": cites}),
                       model=model, usage=Usage(500, 120))


def facts():
    return facts_from_metrics(METRICS, GOALS)


def test_facts_carry_ids_values_and_goals():
    fs = facts()
    assert [f.id for f in fs] == ["F1", "F2", "F3", "G1"]
    assert fs[1].value == "6 hours (target 4, met)" and fs[0].source == "pilot_result:r1"
    assert fs[3].label.startswith("Goal agreed at the start")


def test_keeps_a_story_whose_numbers_all_come_from_cited_confirmed_facts():
    llm = FakeLLM([reply("14 parts with no spare, found in a 30 day pilot",
                         "The plant wanted to find parts with no spare before they stopped the line.",
                         "Racklore found 14 discontinued parts with no spare and the plant confirmed 6 hours of "
                         "unplanned stop avoided.", ["F1", "F2", "F3", "G1"])])
    out = draft(llm, fs := facts())
    assert out.ai_status == "ok" and out.title.startswith("14 parts") and out.model == "fake-model-1"
    assert [f.id for f in out.cites] == ["F1", "F2", "F3", "G1"]
    prompt = llm.calls[0]["messages"][0].text
    assert "[F1] Found 14 discontinued parts with no spare: 14 parts" in prompt
    assert "Plant" not in prompt.split("Facts:")[0]              # the AI never gets the plant's name
    assert "quote" in llm.calls[0]["system"].lower()            # the prompt forbids inventing quotes
    assert FEATURE == "case_study" and "AI" in LABEL and len(fs) == 4


def test_drops_a_number_no_confirmed_fact_carries():
    out = draft(FakeLLM([reply("Saved 40 hours", "p", "Racklore found 14 parts.", ["F1"])]), facts())
    assert out.ai_status == "failed" and out.title is None and "40" in out.message
    out = draft(FakeLLM([reply("t", "p", "The plant avoided 6 hours.", ["F1"])]), facts())   # 6 is F2, not cited
    assert out.ai_status == "failed" and "6" in out.message
    out = draft(FakeLLM([reply("t", "p", "Downtime fell 25%.", ["F1", "F2"])]), facts())     # computed number
    assert out.ai_status == "failed" and "25" in out.message


def test_drops_invented_quotes_names_and_safety_claims():
    for found in ('"It saved our line," said the maintenance manager.',
                  "“Best tool we have,” the plant manager said.",
                  "Racklore found 14 parts; every replacement is compatible.",
                  "We guarantee 14 parts found at every plant."):
        out = draft(FakeLLM([reply("t", "p", found, ["F1"])]), facts())
        assert out.ai_status == "failed", found
    out = draft(FakeLLM([reply("t", "p", "Racklore found 14 parts at Acme Stamping.", ["F1"])]), facts(),
                forbidden_names=["Acme Stamping", "Plant North"])
    assert out.ai_status == "failed" and "name" in out.message


def test_cites_must_be_given_ids_and_at_least_one_confirmed_result():
    out = draft(FakeLLM([reply("t", "p", "A 30 day pilot.", ["F3"])]), facts())   # only the plan length
    assert out.ai_status == "failed" and "confirmed result" in out.message
    out = draft(FakeLLM([reply("t", "p", "Found parts.", ["F9"])]), facts())
    assert out.ai_status == "failed"


def test_unreadable_reply_outage_and_not_configured():
    assert draft(FakeLLM([LLMResponse(text="not json", model="m", usage=Usage(1, 1))]), facts()).ai_status == "failed"

    class Down:
        def complete(self, *a, **k):
            raise TimeoutError("provider down")

    out = draft(Down(), facts())
    assert out.ai_status == "failed" and "try again" in out.message
    assert draft(None, facts()).ai_status == "not_configured"


def test_check_is_pure_and_fallback_is_built_from_facts_only():
    reason, cited = check("t", "p", "Racklore found 14,000.0 parts.", ["F1"],
                          [Fact("F1", "Parts found", "14000 parts", "pilot_result:x")])
    assert reason is None and cited[0].id == "F1"
    fb = fallback(facts())
    assert fb.ai_status == "ok" and fb.model is None
    assert "Found 14 discontinued parts with no spare: 14 parts" in fb.found
    assert "Find parts with no spare" in fb.problem
    assert check(fb.title, fb.problem, fb.found, [f.id for f in facts()], facts())[0] is None
