"""PLC diff summary (brief 97): FakeLLM only, no network. AI rewords a deterministic diff, cites rungs, never
suggests acting on the PLC."""
from __future__ import annotations

import json
from pathlib import Path

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.plc_diff_summary import AI_LABEL, RULE_LABEL, is_unsafe, summarise_diff
from parser.formats.logic_diff import diff_logic

FIX = Path(__file__).resolve().parents[2] / "parser" / "tests" / "fixtures"
DIFF = diff_logic((FIX / "plc_change_v1.L5X").read_bytes(), (FIX / "plc_change_v2.L5X").read_bytes()).to_dict()


def reply(obj) -> LLMResponse:
    return LLMResponse(text=json.dumps(obj), usage=Usage(input_tokens=900, output_tokens=120), model="fake-1")


def test_without_a_provider_the_summary_comes_from_the_diff():
    s = summarise_diff(None, DIFF)
    assert s.label == RULE_LABEL and s.ai_status == "not_configured"
    assert s.summary.startswith("3 rungs changed, 2 added, 1 removed.")
    assert "preset Jam_Tmr.PRE: 3000 -> 1500" in s.highlights
    assert "setpoint Torque_Limit: 12.5 -> 15.0" in s.highlights
    assert "MainProgram/Faults rung 3" in s.citations
    assert "Read-only" in s.read_only_note


def test_ai_summary_keeps_only_real_citations_and_drops_advice():
    llm = FakeLLM([reply({
        "summary": "The overtorque fault now also needs the capper running (MainProgram/Faults rung 3). "
                   "The jam timer preset was cut from 3 s to 1.5 s, so jams are flagged sooner. "
                   "You should revert the preset to 3000 with an online edit.",
        "highlights": ["Alarm bit 12 moved to bit 14", "Go online and force Alarm[12]."],
        "citations": ["MainProgram/Faults rung 3", "MainProgram/Faults rung 77"]})])
    s = summarise_diff(llm, DIFF)
    assert s.label == AI_LABEL and s.ai_status == "ok" and s.model == "fake-1"
    assert s.citations == ["MainProgram/Faults rung 3"]
    assert "revert" not in s.summary and "online" not in s.summary
    assert s.highlights == ["Alarm bit 12 moved to bit 14"] and s.dropped == 2
    assert s.usage.input_tokens == 900
    prompt = llm.calls[0]["messages"][0].text
    assert "XIC(Capper_Running)" in prompt and "Never suggest editing" in llm.calls[0]["system"]


def test_uncited_or_bad_output_falls_back():
    s = summarise_diff(FakeLLM([reply({"summary": "Lots changed.", "citations": []})]), DIFF)
    assert s.ai_status == "invalid_output" and s.label == RULE_LABEL
    s = summarise_diff(FakeLLM([LLMResponse(text="nope"), LLMResponse(text="still no")]), DIFF)
    assert s.ai_status == "invalid_output"


def test_nothing_to_summarise():
    same = diff_logic((FIX / "plc_change_v1.L5X").read_bytes(), (FIX / "plc_change_v1.L5X").read_bytes()).to_dict()
    llm = FakeLLM([])
    s = summarise_diff(llm, same)
    assert s.ai_status == "nothing_to_summarise" and llm.calls == []


def test_guard():
    assert is_unsafe("Go online and change the preset back.")
    assert is_unsafe("The preset should be restored to 3000.")
    assert is_unsafe("You should change the timer preset.")
    assert is_unsafe("Download it to the PLC tonight.")
    assert not is_unsafe("The jam timer preset changed from 3000 to 1500 ms.")
    assert not is_unsafe("Rung 3 now also checks that the capper is running.")
