"""What changed card wording (brief 157): FakeLLM only. AI rewords the rule's card from computed facts; any number
or record that is not in the facts, or any advice to act on the PLC, gives the rule's own text back."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.what_changed import AI_LABEL, RULE_LABEL, facts, phrase_card
from rules import what_changed as wc
from rules.impact import ImpactStop

AS_OF = date(2026, 12, 10)
WEEK = datetime(2026, 12, 4, tzinfo=timezone.utc)
BASE = datetime(2026, 11, 6, tzinfo=timezone.utc)


def _stops(machine, fault, base_per_week, week_n, minutes, hour):
    out = []
    for wk in range(4):
        for i in range(base_per_week):
            t = BASE + timedelta(days=7 * wk + i, hours=hour)
            out.append(ImpactStop(start=t, end=t + timedelta(minutes=minutes), machine=machine, fault_code=fault,
                                  ref=f"stop:{machine}:{t:%m%d}"))
    for i in range(week_n):
        t = WEEK + timedelta(days=i, hours=hour)
        out.append(ImpactStop(start=t, end=t + timedelta(minutes=minutes), machine=machine, fault_code=fault,
                              ref=f"stop:{machine}:{t:%m%d}"))
    return out


PLC = wc.WhatChangedPlcChange(ref="plc_change:p1", machine="Filler", at=datetime(2026, 12, 3, 15, tzinfo=timezone.utc),
                              rungs=(14,), by="J. Diaz")
RESULT = wc.compute(as_of=AS_OF, stops=_stops("Filler", "E-101", 2, 6, 30, 8) + _stops("Capper", "S-02", 4, 4, 38, 14),
                    plc_changes=[PLC], line="Line 2")


def reply(obj) -> LLMResponse:
    return LLMResponse(text=json.dumps(obj), usage=Usage(input_tokens=500, output_tokens=60), model="fake-1")


def test_rule_card_first():
    assert RESULT.card.text.startswith("Downtime up ") and "after a PLC change on Dec 3 (rung 14, by J. Diaz)" in RESULT.card.text


def test_ai_rewords_from_the_facts_only():
    before, after = f"{RESULT.changes[0].before:.0f}", f"{RESULT.changes[0].after:.0f}"
    text = (f"Downtime on Line 2 rose from {before} to {after} minutes this week. Most of it is Filler fault E-101, "
            "which tripled; a PLC change to rung 14 by J. Diaz on Dec 3 came just before.")
    llm = FakeLLM([reply({"text": text, "cites": ["plc_change:p1"]})])
    p = phrase_card(llm, RESULT)
    assert p.label == AI_LABEL and p.ai_status == "ok" and p.text == text and p.cites == ["plc_change:p1"]
    assert p.rule_text == RESULT.card.text and p.model == "fake-1"
    sent = llm.calls[0]["messages"][0].text
    assert "stop:Capper" not in sent                      # no raw stops beyond the computed refs
    assert "Never suggest editing" in llm.calls[0]["system"]


def test_a_number_not_in_the_facts_gives_the_rule_text():
    llm = FakeLLM([reply({"text": "Downtime rose 52% and cost $9,400 this week.", "cites": []})])
    p = phrase_card(llm, RESULT)
    assert p.label == RULE_LABEL and p.ai_status == "invalid_output" and p.text == RESULT.card.text


def test_an_unknown_record_gives_the_rule_text():
    llm = FakeLLM([reply({"text": "Filler E-101 tripled after the PLC change on Dec 3.", "cites": ["plc_change:zzz"]})])
    assert phrase_card(llm, RESULT).ai_status == "invalid_output"


def test_advice_to_act_on_the_plc_is_dropped():
    llm = FakeLLM([reply({"text": "Filler E-101 tripled after the PLC change on Dec 3. You should revert rung 14 "
                                  "with an online edit.", "cites": ["plc_change:p1"]})])
    p = phrase_card(llm, RESULT)
    assert p.ai_status == "ok" and p.dropped == 1 and p.text == "Filler E-101 tripled after the PLC change on Dec 3."


def test_no_provider_and_nothing_to_phrase():
    assert phrase_card(None, RESULT).ai_status == "not_configured"
    empty = wc.compute(as_of=AS_OF, stops=[])
    llm = FakeLLM([])
    p = phrase_card(llm, empty)
    assert p.ai_status == "nothing_to_phrase" and p.text == wc.NO_CHANGE and llm.calls == []


def test_facts_hold_computed_changes_and_drivers():
    f = facts(RESULT)
    d = f["changes"][0]["drivers"]
    assert [x["id"] for x in d] == ["stop:Filler:1204", "plc_change:p1"] and d[1]["rungs"] == [14]
