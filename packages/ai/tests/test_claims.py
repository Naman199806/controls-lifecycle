"""Brief 354: the right number on the right label. The corpus is in claims_cases.py; FakeLLM only."""
from __future__ import annotations

import json
from datetime import date

import pytest

from ai.core import claims
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall
from ai.features.line_assistant import answer_dict, ask, execute_tool
from ai.features.line_assistant.evals import demo_context

import claims_cases as cases

_BAD = cases.bad_cases()
_GOOD = cases.good_cases()


def test_the_corpus_is_large_enough():
    assert len({t for _, _, t in _BAD}) >= 40 and len(_GOOD) >= 40


@pytest.mark.parametrize("feature,run,text", _BAD, ids=[f"{f}: {t}" for f, _, t in _BAD])
def test_a_wrong_label_machine_period_direction_or_sum_is_not_shown(feature, run, text):
    assert not run(text)


@pytest.mark.parametrize("feature,run,text", _GOOD, ids=[f"{f}: {t}" for f, _, t in _GOOD])
def test_a_correct_answer_is_still_shown(feature, run, text):
    assert run(text)


# ---- the model's claims ---------------------------------------------------------------------

def _ask_with(evidence, summary=""):
    ctx = demo_context()
    data, _ = execute_tool(ctx, "line_kpis", {})
    cur = data["current"]["source_id"]
    llm = FakeLLM([LLMResponse(tool_calls=[ToolCall("1", "line_kpis", {})]),
                   LLMResponse(text=json.dumps({"summary": summary, "evidence": evidence(cur)}))])
    return ask(llm, ctx, "What is availability this week?"), cur


@pytest.mark.parametrize("claim,shown", [
    ({"field": "availability_pct", "period": "current"}, True),
    ({"field": "quality_pct"}, False),                       # the source's quality is another number
    ({"field": "made_up_pct"}, False),
    ({"field": "availability_pct", "period": "previous"}, False),
    ({"field": "availability_pct", "machine": "Cap press", "source": "nowhere"}, False),
])
def test_a_claim_is_looked_up_in_the_source_never_taken_on_trust(claim, shown):
    text = "Availability was 95.1%"
    a, cur = _ask_with(lambda cur: [{"text": text, "sources": [cur],
                                     "claims": [{"value": 95.1, "source": cur, **claim}]}])
    assert any(e.text == text for e in a.evidence) is shown


def test_the_prompt_asks_for_claims():
    a_prompt = __import__("ai.features.line_assistant", fromlist=["SYSTEM_PROMPT"]).SYSTEM_PROMPT
    assert '"claims"' in a_prompt and '"field"' in a_prompt


# ---- the plain table ------------------------------------------------------------------------

def test_a_dropped_sentence_leaves_the_figures_as_a_table_with_sources():
    a, cur = _ask_with(lambda cur: [{"text": "Availability was 98.1% and quality was 95.1%", "sources": [cur]}],
                       summary="Availability was 98.1%.")
    assert a.summary is None and len(a.dropped) == 2
    texts = [e.text for e in a.evidence]
    assert any(t.startswith("Availability") and t.endswith(": 95.1%") for t in texts)
    assert any(t.startswith("Quality") and t.endswith(": 98.1%") for t in texts)
    assert all(e.sources and set(e.sources) <= {c.id for c in a.citations} for e in a.evidence)
    d = answer_dict(a)
    assert d["figures"] and all(r["source"] and r["value"] for r in d["figures"])
    json.dumps(d)


def test_nothing_dropped_means_no_table():
    a, _ = _ask_with(lambda cur: [{"text": "Availability was 95.1%", "sources": [cur]}])
    assert a.figures == [] and len(a.evidence) == 1


def test_copilot_appends_the_table():
    devices = [cases._device("Filler_IO", "1756-IB16", "A")]
    items = [cases.StoreroomItem(catalog_number="1756-IB16", raw_catalog_number="1756-IB16", series="A",
                                 description=None, manufacturer="Rockwell Automation", qty_on_hand=2,
                                 bin_location="A-12", min_qty=None, unit_cost=None)]
    ctx = cases.PlantContext(devices, items, cases.match_installed_base(devices, items))
    llm = FakeLLM([LLMResponse(tool_calls=[ToolCall("1", "spares_for", {"device_name": "Filler_IO"})]),
                   LLMResponse(text="Filler_IO has 5 spares in stock. The bin is A-12.")])
    got = cases.answer(llm, "Spares for Filler_IO?", ctx)
    assert got.text.startswith("The bin is A-12.") and "Figures on file:" in got.text and ": 2 [spares_for]" in got.text
    assert "5 spares" not in got.text and got.dropped


def test_a_question_cannot_supply_a_rate():
    llm = FakeLLM([LLMResponse(text="Yes, availability was 95.1%.")])
    got = cases.answer(llm, "Was availability 95.1%?", cases.PlantContext())
    assert "Yes, availability" not in got.text


# ---- the reader -----------------------------------------------------------------------------

def test_a_decimal_comma_is_one_number():
    assert claims.normalize("disponibilidad 95,1 %, 1,240 piezas") == "disponibilidad 95.1 %, 1,240 piezas"


def test_names_come_from_the_kpi_library():
    from rules.kpi_library import get_def

    for key, metric in (("oee", "oee"), ("availability", "availability"), ("quality_rate", "quality"),
                        ("scrap_pct", "scrap")):
        s = claims.Sources()
        s.add_text("a", f"{get_def(key).name} 50%")
        assert s.facts[0].metric == metric


def test_two_companies_never_share_a_figure():
    one, two = claims.Sources(["Press A"]), claims.Sources(["Press B"])
    one.add_fact("x", "OEE 71.2%")
    two.add_fact("x", "OEE 55.5%")
    assert one.check("OEE was 71.2%.") is None and two.check("OEE was 71.2%.") is not None
    assert [r.value for r in two.quoted(["x"])] == ["OEE 55.5%"] and one.unknown("OEE 55.5%") == ["55.5"]


def test_a_weekday_needs_that_days_figure():
    s = claims.Sources(now=__import__("datetime").datetime(2026, 12, 7))
    s.add_data({"source_id": "d", "day": "2026-12-02", "oee_pct": 79.4})
    assert s.check("OEE was 79.4% on Wednesday") is None
    assert s.check("OEE was 79.4% on Thursday") is not None
    assert s.facts[0].window == (date(2026, 12, 2), date(2026, 12, 2))
