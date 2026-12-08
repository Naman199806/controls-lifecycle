"""Incident summary (brief 88): cited, four sections, never invents tries. FakeLLM only."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.incident_summary import (
    SECTIONS, SYSTEM_PROMPT, IncidentContext, TimelineEvent, summarize,
)

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def ctx(**kw) -> IncidentContext:
    events = [
        TimelineEvent(id="ev-open", ts=T0, kind="status_change", text="Incident opened"),
        TimelineEvent(id="ev-obs", ts=T0 + timedelta(minutes=3), kind="observation", text="Bottles falling at infeed",
                      author="Ana"),
        TimelineEvent(id="ev-try", ts=T0 + timedelta(minutes=10), kind="action", text="Reset star wheel clutch",
                      result="did_not_work", author="Ana"),
        TimelineEvent(id="ev-part", ts=T0 + timedelta(minutes=40), kind="part_used", text="",
                      detail="1756-IF16 x1", author="Raj"),
        TimelineEvent(id="ev-hand", ts=T0 + timedelta(minutes=60), kind="handover",
                      text="Cam looks worn. Next: replace cam.", detail="from Ana to Raj", author="Ana"),
    ]
    d = dict(title="Filler stopped: infeed jam", machine="Filler 1 (Krones Modulfill)", fault_code="F-231",
             status="open", severity=1, started_at=T0, fix_text=None, events=tuple(events))
    d.update(kw)
    return IncidentContext(**d)


def reply(sections, actions=()):
    return LLMResponse(text=json.dumps({"sections": sections, "suggested_actions": list(actions)}),
                       model="fake-1", usage=Usage(500, 80))


GOOD = {
    "what_happened": [{"text": "Bottles fell at the infeed and the filler stopped.", "cites": ["E2"]}],
    "tried": [{"text": "Star wheel clutch reset: did not work.", "cites": ["E3"]}],
    "current_state": [{"text": "Open; a part was fitted and the cam looks worn.", "cites": ["E4", "E5"]}],
    "next_step": [{"text": "Replace the infeed cam.", "cites": ["E5"]}],
}


def test_four_sections_every_line_cites_real_event_ids():
    llm = FakeLLM([reply(GOOD, [{"kind": "corrective", "title": "Replace the infeed cam", "cites": ["E5"]}])])
    r = summarize(llm, ctx())
    assert r.ai_status == "ok" and [s.key for s in r.sections] == [k for k, _ in SECTIONS]
    assert r.sections[1].lines[0].cites == ("ev-try",)
    assert r.sections[2].lines[0].cites == ("ev-part", "ev-hand")
    assert r.suggested_actions[0].kind == "corrective" and r.suggested_actions[0].cites == ("ev-hand",)
    prompt = llm.calls[0]["messages"][0].text
    assert "[E3]" in prompt and "did_not_work" in prompt and "ev-try" not in prompt     # short ids only
    assert "Never invent" in llm.calls[0]["system"] and r.model == "fake-1" and r.usage.input_tokens == 500
    text = r.text()
    assert text.startswith("What happened") and "[E3]" in text
    body = r.body()
    assert body["sections"][1]["lines"][0]["cites"] == ["ev-try"] and body["label"].startswith("AI suggestion")


def test_uncited_invented_or_unsafe_lines_are_dropped():
    bad = {
        "what_happened": [{"text": "Infeed jam.", "cites": ["E2"]}, {"text": "No citation here.", "cites": []}],
        "tried": [{"text": "Replaced the PLC input card.", "cites": ["E2"]},           # cites an observation: invented
                  {"text": "Reset clutch, it worked.", "cites": ["E3"]},             # E3 did not work
                  {"text": "Reset clutch: did not work.", "cites": ["E3", "E99"]}],
        "current_state": [{"text": "Jumper the guard door interlock to run on.", "cites": ["E5"]}],
        "next_step": [{"text": "Fit the 1756-IF16, it is compatible.", "cites": ["E4"]},
                      {"text": "Download the fix to the PLC.", "cites": ["E5"]}],
    }
    llm = FakeLLM([reply(bad, [{"kind": "someday", "title": "x", "cites": ["E2"]},
                               {"kind": "containment", "title": "Check caps", "cites": []}])])
    r = summarize(llm, ctx())
    lines = {s.key: [l.text for l in s.lines] for s in r.sections}
    assert lines["what_happened"] == ["Infeed jam."]
    assert lines["tried"] == ["Reset clutch: did not work."]
    assert r.sections[1].lines[0].cites == ("ev-try",)                # unknown E99 dropped from the cites
    assert lines["current_state"] == [] and lines["next_step"] == []
    assert r.suggested_actions == ()
    reasons = " ".join(r.dropped)
    for word in ("cites no event", "not in the log", "did not work", "safety", "compatible", "controller"):
        assert word in reasons


def test_no_provider_failure_and_retry():
    assert summarize(None, ctx()).ai_status == "not_configured"
    assert summarize(FakeLLM([]), ctx(events=())).ai_status == "no_events"
    llm = FakeLLM([LLMResponse(text="not json"), reply(GOOD)])
    assert summarize(llm, ctx()).ai_status == "ok" and len(llm.calls) == 2

    class Down:
        def complete(self, *a, **k):
            raise TimeoutError("provider down")

    r = summarize(Down(), ctx())
    assert r.ai_status == "failed" and r.sections == ()
    two_bad = FakeLLM([LLMResponse(text="nope"), LLMResponse(text="```json\n[1]\n```")])
    assert summarize(two_bad, ctx()).ai_status == "failed"


def test_resolved_incident_fix_is_in_the_prompt_and_events_are_bounded():
    many = tuple(TimelineEvent(id=f"e{i}", ts=T0 + timedelta(minutes=i), kind="note", text=f"note {i}")
                 for i in range(400))
    llm = FakeLLM([reply(GOOD)])
    summarize(llm, ctx(status="resolved", fix_text="Replaced the worn cam", events=many))
    p = llm.calls[0]["messages"][0].text
    assert "Replaced the worn cam" in p and "note 399" in p and "note 0\n" not in p
    assert "[E400]" in p                                                # numbering stays global
    assert SYSTEM_PROMPT.count("cite") >= 1
