"""ai.features.selection: free text -> proposed requirement fields, each quoted from the text (brief 79).

FakeLLM only, no network. The AI proposes; fixed rules in rules.selection decide spec fit.
"""
from __future__ import annotations

import json

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.selection import (
    FEATURE, RequirementProposal, SelectionTextError, propose_requirement, read_requirement_rules,
)

BOTTLE = "Detect clear PET bottle, 2 m/s, 50 mm gap, washdown, 24 VDC PNP, M12"


def reply(fields, notes=None):
    return LLMResponse(text=json.dumps({"fields": fields, "notes": notes}), usage=Usage(100, 50), model="fake-1")


GOOD = [
    {"name": "clear_objects", "value": True, "quote": "clear PET bottle"},
    {"name": "object_speed_m_s", "value": 2, "quote": "2 m/s"},
    {"name": "object_gap_mm", "value": 50, "quote": "50 mm gap"},
    {"name": "washdown", "value": True, "quote": "washdown"},
    {"name": "supply_v", "value": 24, "quote": "24 VDC"},
    {"name": "supply_type", "value": "DC", "quote": "24 VDC"},
    {"name": "output", "value": "pnp", "quote": "PNP"},
    {"name": "connector", "value": "m12", "quote": "M12"},
]


def by_name(p: RequirementProposal):
    return {f.name: f for f in p.fields}


def test_ai_fields_become_a_requirement():
    llm = FakeLLM([reply(GOOD)])
    p = propose_requirement(llm, BOTTLE)
    r = p.requirement
    assert (r.clear_objects, r.object_speed_m_s, r.object_gap_mm, r.washdown) == (True, 2, 50, True)
    assert (r.supply_v, r.supply_type, r.output, r.connector) == (24, "DC", "pnp", "m12")
    assert p.ai_status == "used" and p.model == "fake-1"
    assert all(f.origin == "ai" for f in p.fields)
    assert p.dropped == []
    assert "needs review" in p.label.lower() or "check" in p.label.lower()


def test_prompt_lists_fields_and_forbids_verdicts():
    llm = FakeLLM([reply(GOOD)])
    propose_requirement(llm, BOTTLE)
    system = llm.calls[0]["system"]
    assert "quote" in system and "sensing_range_mm" in system
    assert "never" in system.lower() and "compatible" in system.lower()
    assert BOTTLE in llm.calls[0]["messages"][0].text


def test_field_without_a_real_quote_is_dropped():
    fields = GOOD + [{"name": "ip_rating", "value": "IP69K", "quote": "IP69K rated"}]
    p = propose_requirement(FakeLLM([reply(fields)]), BOTTLE)
    assert p.requirement.ip_rating is None
    d = next(x for x in p.dropped if x.name == "ip_rating")
    assert "not in the text" in d.reason


def test_number_not_in_quote_is_dropped():
    fields = [{"name": "supply_v", "value": 48, "quote": "24 VDC"}]
    p = propose_requirement(FakeLLM([reply(fields)]), BOTTLE)
    assert "supply_v" not in by_name(p) or by_name(p)["supply_v"].origin == "rule"
    assert p.requirement.supply_v == 24        # the rule reader fills it from the text instead
    assert any(d.name == "supply_v" and "number" in d.reason for d in p.dropped)


def test_unit_conversion_is_allowed():
    text = "Detect a carton at 1.2 m distance"
    fields = [{"name": "sensing_range_mm", "value": 1200, "quote": "1.2 m distance"}]
    p = propose_requirement(FakeLLM([reply(fields)]), text)
    assert p.requirement.sensing_range_mm == 1200


def test_unknown_field_and_bad_value_dropped():
    fields = [{"name": "colour", "value": "red", "quote": "clear"},
              {"name": "output", "value": "pnp_or_npn", "quote": "PNP"}]
    p = propose_requirement(FakeLLM([reply(fields)]), BOTTLE)
    reasons = {d.name: d.reason for d in p.dropped}
    assert "not a requirement field" in reasons["colour"]
    assert "invalid" in reasons["output"]
    assert p.requirement.output == "pnp"      # rule reader still found PNP in the text


def test_duplicate_field_keeps_first():
    fields = [{"name": "output", "value": "pnp", "quote": "PNP"}, {"name": "output", "value": "npn", "quote": "PNP"}]
    p = propose_requirement(FakeLLM([reply(fields)]), BOTTLE)
    assert p.requirement.output == "pnp"
    assert any(d.name == "output" and "duplicate" in d.reason for d in p.dropped)


def test_rule_reader_fills_gaps_the_ai_missed():
    p = propose_requirement(FakeLLM([reply(GOOD[:2])]), BOTTLE)
    f = by_name(p)
    assert f["clear_objects"].origin == "ai"
    assert f["output"].origin == "rule" and f["output"].quote == "PNP"
    assert p.requirement.connector == "m12"


def test_no_provider_uses_the_rule_reader():
    p = propose_requirement(None, BOTTLE)
    assert p.ai_status == "not_configured"
    r = p.requirement
    assert (r.clear_objects, r.object_speed_m_s, r.object_gap_mm, r.washdown) == (True, 2, 50, True)
    assert (r.supply_v, r.supply_type, r.output, r.connector) == (24, "DC", "pnp", "m12")
    assert all(f.origin == "rule" for f in p.fields)
    assert by_name(p)["clear_objects"].quote == "clear PET bottle"


def test_invalid_json_twice_falls_back_to_rules():
    llm = FakeLLM([LLMResponse(text="not json"), LLMResponse(text="still not")])
    p = propose_requirement(llm, BOTTLE)
    assert p.ai_status == "failed"
    assert p.requirement.output == "pnp"


def test_provider_error_falls_back():
    class Boom:
        def complete(self, *a, **k):
            from parser import AppError
            raise AppError("provider down")

    p = propose_requirement(Boom(), BOTTLE)
    assert p.ai_status == "failed" and p.requirement.washdown is True


@pytest.mark.parametrize("text, expect", [
    ("inductive M18 barrel, 8 mm range, NPN", {"sensing": "inductive", "mounting": "m18_barrel", "sensing_range_mm": 8, "output": "npn"}),
    ("ultrasonic level sensor 4-20 mA, IP67, -20 to 60 °C", {"sensing": "ultrasonic", "output": "analog_current", "ip_rating": "IP67", "ambient_min_c": -20, "ambient_max_c": 60}),
    ("through-beam, 120 VAC relay", {"sensing": "through_beam", "supply_v": 120, "supply_type": "AC", "output": "relay"}),
    ("background suppression, IO-Link, response 2 ms", {"sensing": "background_suppression", "output": "io_link", "max_response_ms": 2}),
    ("glass vial detection with IP69K", {"clear_objects": True, "ip_rating": "IP69K"}),
])
def test_rule_reader_cases(text, expect):
    got = {f.name: f.value for f in read_requirement_rules(text)}
    for k, v in expect.items():
        assert got.get(k) == v, (k, got)
    for f in read_requirement_rules(text):
        assert f.quote.lower() in text.lower()


def test_empty_and_too_long_text_rejected():
    with pytest.raises(SelectionTextError) as e:
        propose_requirement(None, "   ")
    assert e.value.code == "AI_SELECTION_TEXT_INVALID"
    with pytest.raises(SelectionTextError):
        propose_requirement(None, "x" * 2001)


def test_proposal_never_says_compatible():
    p = propose_requirement(FakeLLM([reply(GOOD, notes="This part is compatible and safe to install")]), BOTTLE)
    text = p.model_dump_json().lower()
    assert "compatible" not in text and "safe to install" not in text


def test_feature_name():
    assert FEATURE == "selection_requirement"
