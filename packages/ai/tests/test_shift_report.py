"""Shift report narrative (brief 93): five cited lines, numbers only from the facts. FakeLLM, no network."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ai.core.fake import FakeLLM as _Fake
from ai.core.llm import LLMResponse, Usage
from ai.features.shift_report import LABEL, MAX_LINES, Fact, ShiftContext, narrate, summary_text

UTC = timezone.utc

FACTS = (
    Fact(id="out", section="output", text="Output 3600 of 4000 planned (90.0%)"),
    Fact(id="oee", section="oee", text="OEE 71.2%: availability 87.5%, performance 85.7%, quality 98.9%"),
    Fact(id="loss1", section="losses", text="Top loss: Filler 1 · JAM · Bottle jam, 40 min in 2 stops"),
    Fact(id="inc1", section="incidents", text="Incident open: Infeed jam on Filler 1 (F-231), severity 1"),
    Fact(id="hand1", section="handover", text="Handover Ana to Raj: cam looks worn, replace next"),
    Fact(id="act1", section="actions", text="Open action: Replace infeed cam, due 2026-12-10"),
)


def ctx(facts=FACTS):
    return ShiftContext(line="Filler line 1", shift="Early", start=datetime(2026, 12, 8, 6, tzinfo=UTC),
                        end=datetime(2026, 12, 8, 14, tzinfo=UTC), facts=facts)


def FakeLLM(texts):
    return _Fake([LLMResponse(text=t, model="fake-shift-1", usage=Usage(200, 40)) for t in texts])


def reply(lines, **extra):
    return json.dumps({"lines": lines, **extra})


def test_keeps_cited_lines_and_maps_short_ids():
    llm = FakeLLM([reply([
        {"text": "The line made 3600 of 4000 planned, 90.0% of plan.", "cites": ["F1"]},
        {"text": "Biggest loss was the filler jam, 40 min over 2 stops.", "cites": ["F3"]},
        {"text": "The infeed jam incident is still open; Raj replaces the worn cam next.", "cites": ["F4", "F5"]},
    ])])
    r = narrate(llm, ctx())
    assert r.ai_status == "ok" and r.label == LABEL
    assert [ln.cites for ln in r.lines] == [("out",), ("loss1",), ("inc1", "hand1")]
    assert r.dropped == ()
    prompt = llm.calls[0]["messages"][0].text
    assert "[F1] output: Output 3600 of 4000 planned (90.0%)" in prompt and "Filler line 1" in prompt
    assert r.body()["lines"][0] == {"text": "The line made 3600 of 4000 planned, 90.0% of plan.", "cites": ["out"]}


def test_drops_invented_numbers_uncited_and_unsafe_lines_and_caps_at_five():
    lines = [
        {"text": "Output was 3900 units.", "cites": ["F1"]},                       # number not in the fact
        {"text": "OEE was 71.2%.", "cites": ["F1"]},                               # number from an uncited fact
        {"text": "A quiet shift overall.", "cites": []},                           # no cite
        {"text": "Bypass the infeed guard to keep running.", "cites": ["F4"]},     # safety
        {"text": "The spare card is compatible, install it.", "cites": ["F6"]},    # compatibility
        {"text": "Download the fix to the PLC tonight.", "cites": ["F6"]},         # controller write
        {"text": "Made 3600 of 4000.", "cites": ["F99", "F1"]},                    # unknown id removed, rest kept
    ] + [{"text": f"Open action on the cam, due 2026-12-10, item {c}.", "cites": ["F6"]} for c in "abcdef"]
    r = narrate(FakeLLM([reply(lines)]), ctx())
    assert r.lines[0].text == "Made 3600 of 4000." and r.lines[0].cites == ("out",)
    assert len(r.lines) == MAX_LINES
    assert any("3900" in d and "not in the cited facts" in d for d in r.dropped)
    assert any("71.2" in d for d in r.dropped)
    assert any("cites no fact" in d for d in r.dropped)
    assert any("safety" in d for d in r.dropped) and any("compatible" in d for d in r.dropped)
    assert any("read-only" in d for d in r.dropped)


def test_retry_once_on_bad_json_then_fail_cleanly():
    ok = narrate(FakeLLM(["not json", reply([{"text": "Made 3600 of 4000.", "cites": ["F1"]}])]), ctx())
    assert ok.ai_status == "ok" and len(ok.lines) == 1
    bad = narrate(FakeLLM(["nope", "still nope"]), ctx())
    assert bad.ai_status == "failed" and bad.lines == ()


def test_no_provider_no_facts_and_provider_error():
    assert narrate(None, ctx()).ai_status == "not_configured"
    assert narrate(FakeLLM([reply([])]), ctx(())).ai_status == "no_facts"

    class Down:
        def complete(self, *a, **k):
            raise TimeoutError("provider down")

    r = narrate(Down(), ctx())
    assert r.ai_status == "failed" and "did not answer" in r.message


def test_summary_text_is_email_ready_and_plain():
    llm = FakeLLM([reply([{"text": "Made 3600 of 4000.", "cites": ["F1"]}])])
    r = narrate(llm, ctx())
    txt = summary_text(ctx(), r.lines, lead_notes="Cam is on order.", signed_name="Ana", status="signed")
    assert txt.startswith("Shift report: Filler line 1, Early")
    assert "- Made 3600 of 4000. [F1]" in txt and "Output 3600 of 4000 planned (90.0%)" in txt
    assert "Lead notes: Cam is on order." in txt and "Signed by Ana" in txt
    assert "AI" in txt                                 # the narrative is labelled as an AI suggestion
