"""Rung explanation (brief 92): plain-language "this fault turns on when ...", cited to program/routine/rung.

FakeLLM only. Guardrails are fixed rules and are tested here: never force, bypass, jumper, toggle bits or
edit online; always the lockout/tagout reminder; "right now" only from current live values.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.rung_explain import AI_LABEL, FEATURE, explain_rung, is_unsafe
from parser.formats.logic_trace import build_logic_index
from rules import fault_trace as ft

FIX = Path(__file__).resolve().parents[2] / "parser" / "tests" / "fixtures" / "trace_capper_faults.L5X"
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def ix():
    return build_logic_index(FIX)


def trace(ix, live=True, **kw):
    vals = [ft.LiveValue(tag=t, value=v, ts=NOW - timedelta(seconds=3)) for t, v in
            (("Flt_Capper_Jam", 1), ("Jam_Tmr.DN", 1), ("Capper_Running", 1), ("Cap_Present", 0))] if live else []
    return ft.build_fault_trace(ix, kw.pop("code", "E-104"), values=vals, live_connected=live, now=NOW, **kw)


def reply(**d) -> LLMResponse:
    body = {"summary": "E-104 latches when the jam timer Jam_Tmr is done (MainProgram/Faults rung 1). The timer "
                       "runs while the capper runs and no cap is at the chute (MainProgram/Faults rung 0).",
            "right_now": "Cap_Present is off, so XIO(Cap_Present) is passing and the jam timer runs.",
            "checks": ["Look at photo eye PE-101 on DI_Slot1 input 5: is the lens dirty or misaligned?",
                       "Check the cap chute for a jam."],
            "citations": ["MainProgram/Faults rung 1", "MainProgram/Faults rung 0"]}
    body.update(d)
    return LLMResponse(text=json.dumps(body), usage=Usage(120, 80), model="fake-model")


def test_explanation_is_labelled_cited_and_carries_loto(ix):
    llm = FakeLLM([reply()])
    out = explain_rung(llm, trace(ix))
    assert out.label == AI_LABEL and out.ai_status == "ok" and FEATURE == "rung_explain"
    assert out.citations == ["MainProgram/Faults rung 1", "MainProgram/Faults rung 0"]
    assert "photo eye" in out.checks[0]
    keys = [s.key for s in out.safety]
    assert keys[0] == "loto" and "read_only" in keys and "1910.147" in out.safety[0].source
    assert out.model == "fake-model" and out.usage.input_tokens == 120
    call = llm.calls[0]
    assert "never" in call["system"].lower() and "forcing" in call["system"].lower()
    facts = call["messages"][0].text
    assert "MainProgram/Faults rung 0" in facts and "Local:1:I.Data.5" in facts and "1756-IB16" in facts


@pytest.mark.parametrize("bad", [
    "Force Cap_Present on to keep running.",
    "You can bypass the photo eye for now.",
    "Jumper DI_Slot1 input 5 to 24 V.",
    "Toggle Flt_Capper_Jam off from the laptop.",
    "Do an online edit to raise the timer preset.",
    "Set the bit Reset_PB to clear it.",
    "Change the preset of Jam_Tmr to 10 s.",
    "Override the interlock.",
])
def test_unsafe_advice_is_detected(bad):
    assert is_unsafe(bad)


@pytest.mark.parametrize("ok", ["Check the photo eye lens.", "Watch Jam_Tmr.ACC climb while the capper runs.",
                                "After lockout, look at the cap chute."])
def test_safe_advice_passes(ok):
    assert not is_unsafe(ok)


def test_unsafe_sentences_are_removed(ix):
    llm = FakeLLM([reply(
        summary="E-104 latches when Jam_Tmr is done (MainProgram/Faults rung 1). Force Cap_Present on to test it.",
        checks=["Jumper the photo eye input to restart.", "Check the cap chute for a jam.",
                "Toggle Flt_Capper_Jam off."])])
    out = explain_rung(llm, trace(ix))
    text = " ".join([out.summary, out.right_now, *out.checks]).lower()
    assert "force" not in text and "jumper" not in text and "toggle" not in text
    assert out.checks == ["Check the cap chute for a jam."] and out.dropped == 3


def test_uncited_or_unknown_citations(ix):
    some = explain_rung(FakeLLM([reply(citations=["MainProgram/Faults rung 1", "Other/Routine rung 99"])]), trace(ix))
    assert some.citations == ["MainProgram/Faults rung 1"] and some.ai_status == "ok"
    none = explain_rung(FakeLLM([reply(citations=["Nowhere rung 3"])]), trace(ix))
    assert none.ai_status == "invalid_output" and none.label != AI_LABEL
    assert "MainProgram/Faults rung 1" in none.summary and none.citations


def test_right_now_comes_only_from_current_values(ix):
    out = explain_rung(FakeLLM([reply()]), trace(ix, live=False))
    assert "No live values" in out.right_now and "passing" not in out.right_now


def test_not_configured_gives_the_rule_summary(ix):
    out = explain_rung(None, trace(ix))
    assert out.ai_status == "not_configured" and out.label == "Generated from the logic, no AI"
    assert out.summary.startswith("E-104 (Flt_Capper_Jam) turns on in MainProgram/Faults rung 1 when")
    assert "XIC Jam_Tmr.DN" in out.summary
    assert "Cap_Present" in out.right_now and out.safety[0].key == "loto"


def test_invalid_json_twice_falls_back(ix):
    llm = FakeLLM([LLMResponse(text="not json"), LLMResponse(text="{}")])
    out = explain_rung(llm, trace(ix))
    assert out.ai_status == "invalid_output" and out.summary and len(llm.calls) == 2


def test_nothing_to_explain_without_a_resolved_tag(ix):
    llm = FakeLLM([])
    out = explain_rung(llm, trace(ix, code="E-200"))
    assert out.ai_status == "nothing_to_explain" and llm.calls == []
