"""Fault history summary (brief 242): plain words about the matched fixes, each line citing a fix. FakeLLM only.

The model may explain what past people wrote. It never ranks causes and never says a part is right or safe.
"""
from __future__ import annotations

import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.fault_history_summary import SYSTEM_PROMPT, PastFix, summarize

FIXES = (
    PastFix(id="a1", why="Same machine, same fault code F004", cause="Fan seized", fix_text="Replaced the heatsink fan",
            parts=("22-FAN1",), minutes=45, fixed_by="Ana", fixed_on="2026-10-20"),
    PastFix(id="b2", why="Same model (PowerFlex 755), same fault code F004", cause="Dust in heatsink", fix_text="Blew out the heatsink",
            parts=(), minutes=20, fixed_by="Raj", fixed_on="2026-09-02"),
)


def reply(lines) -> LLMResponse:
    return LLMResponse(text=json.dumps({"lines": lines}), model="fake-1", usage=Usage(300, 60))


def test_lines_cite_the_fixes_they_rest_on_and_the_prompt_forbids_ranking_and_part_verdicts():
    llm = FakeLLM([reply([{"text": "Ana replaced the heatsink fan, 45 minutes.", "cites": ["F1"]},
                          {"text": "Raj cleaned the heatsink on another drive, 20 minutes.", "cites": ["F2"]}])])
    got = summarize(llm, "PowerFlex 755 F004", FIXES)
    assert got.ai_status == "ok"
    assert [(ln.text, ln.cites) for ln in got.lines] == [
        ("Ana replaced the heatsink fan, 45 minutes.", ("a1",)),
        ("Raj cleaned the heatsink on another drive, 20 minutes.", ("b2",))]
    sent = llm.calls[0]["messages"][0].text
    assert "[F1]" in sent and "Fan seized" in sent and "22-FAN1" in sent
    for rule in ("never rank", "compatible", "safe to install"):
        assert rule in SYSTEM_PROMPT.lower()


def test_a_line_that_cites_nothing_known_is_dropped_and_unknown_ids_are_removed():
    got = summarize(FakeLLM([reply([{"text": "No source for this.", "cites": []},
                                    {"text": "Made up source.", "cites": ["F9"]},
                                    {"text": "Fan replaced.", "cites": ["F1", "F9"]}])]), "x", FIXES)
    assert [(ln.text, ln.cites) for ln in got.lines] == [("Fan replaced.", ("a1",))]
    assert len(got.dropped) == 2


def test_ranking_and_part_verdicts_are_dropped():
    bad = [
        "The most likely cause is the fan.", "The fan is probably the cause.", "Best fix: replace the fan.",
        "Start with the fan, then the heatsink.", "The 22-FAN1 is compatible with this drive.", "That fan is safe to install.",
        "Bypass the interlock to keep running.", "Download the program to the PLC to clear it.",
    ]
    got = summarize(FakeLLM([reply([{"text": t, "cites": ["F1"]} for t in bad])]), "x", FIXES)
    assert got.lines == () and len(got.dropped) == len(bad)


def test_no_fixes_means_no_call_and_no_provider_or_failure_degrades_cleanly():
    llm = FakeLLM([])
    assert summarize(llm, "x", ()).ai_status == "no_fixes" and llm.calls == []
    assert summarize(None, "x", FIXES).ai_status == "not_configured"

    class Boom:
        def complete(self, *a, **k):
            raise RuntimeError("provider down")

    assert summarize(Boom(), "x", FIXES).ai_status == "failed"
    assert summarize(FakeLLM([LLMResponse(text="not json", model="m", usage=Usage(1, 1))] * 2), "x", FIXES).ai_status == "failed"


def test_at_most_one_line_per_fix_plus_one_and_every_line_is_short():
    many = [{"text": f"Line {i} " + "x" * 600, "cites": ["F1"]} for i in range(10)]
    got = summarize(FakeLLM([reply(many)]), "x", FIXES)
    assert len(got.lines) <= len(FIXES) + 1 and all(len(ln.text) <= 300 for ln in got.lines)
