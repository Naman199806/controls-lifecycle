"""PM audit summary (brief 156): two sentences over the rule flags, every flag it relies on cited. FakeLLM only."""
from __future__ import annotations

import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.pm_audit_summary import FlagFact, summarize

FLAGS = [
    FlagFact(id="F1", machine="Stretch wrapper", rule="Failure despite PM",
             text="2 stops for E-101 came within 7 days of this PM being completed"),
    FlagFact(id="F2", machine="Palletizing robot", rule="PM completion",
             text="3 of 6 PMs due in the last 90 days were completed (50%)"),
]


def reply(body, model="fake-1"):
    return LLMResponse(text=json.dumps(body) if not isinstance(body, str) else body, model=model, usage=Usage(200, 40))


def test_two_cited_sentences_are_kept():
    llm = FakeLLM([reply({"summary": "The stretch wrapper had 2 stops within 7 days of its PM [F1]. "
                                     "The palletizing robot completed 3 of 6 due PMs [F2].", "cites": ["F1", "F2"]})])
    out = summarize(llm, FLAGS, line="Pack line 4")
    assert out.ai_status == "ok" and [c.id for c in out.cites] == ["F1", "F2"]
    assert out.text.startswith("The stretch wrapper") and out.model == "fake-1"
    sent = llm.calls[0]["messages"][0].text
    assert "[F1]" in sent and "Pack line 4" in sent and "never" in llm.calls[0]["system"].lower()


def test_no_provider_or_no_flags_makes_no_call():
    assert summarize(None, FLAGS, line="L").ai_status == "not_configured"
    llm = FakeLLM([])
    out = summarize(llm, [], line="L")
    assert out.ai_status == "no_flags" and llm.calls == []


def test_dropped_when_it_cites_nothing_unknown_ids_invents_numbers_or_is_too_long():
    bad = [
        {"summary": "Two machines need attention.", "cites": []},
        {"summary": "The wrapper failed after its PM [F9].", "cites": ["F9"]},
        {"summary": "The wrapper had 5 stops after its PM [F1].", "cites": ["F1"]},
        {"summary": "One [F1]. Two [F2]. Three.", "cites": ["F1", "F2"]},
        {"summary": "The new PM interval is safe to install on the wrapper [F1].", "cites": ["F1"]},
        "not json",
    ]
    for body in bad:
        out = summarize(FakeLLM([reply(body)]), FLAGS, line="L")
        assert out.ai_status == "failed" and out.text is None, body


def test_provider_error_degrades():
    class Boom:
        def complete(self, *a, **k):
            raise RuntimeError("down")

    out = summarize(Boom(), FLAGS, line="L")
    assert out.ai_status == "failed" and "try again" in out.message
