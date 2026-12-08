"""ai.features.pm_tasks (brief 94): PM tasks read from a manual's maintenance schedule, cited and post-checked.
FakeLLM only, synthetic manual pages."""
from __future__ import annotations

import json

import pytest
from parser.documents import PdfPage

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.pm_tasks import AI_LABEL, candidate_lines, suggest_pm_tasks

PAGES = (
    PdfPage(11, ("Safety instructions", "Wear gloves when handling the gripper.")),
    PdfPage(12, ("7 Maintenance schedule",
                 "Check vacuum cups for wear and cracks: every 500 h",
                 "Lubricate linear axis guide rails monthly",
                 "Replace gripper vacuum cups every 6 months",
                 "Clean the light curtain lenses each shift",
                 "Inspect toothed belt tension every 2,000 operating hours")),
)


def reply(obj, model="fake-model-1"):
    return LLMResponse(text=json.dumps(obj), model=model, usage=Usage(500, 120))


def task(page, line, quote, title, kind, value, unit, **kw):
    return {"page": page, "line": line, "quote": quote, "title": title, "kind": kind, "interval_value": value,
            "interval_unit": unit, "confidence": 0.95, **kw}


def test_only_interval_lines_go_to_the_model():
    got = candidate_lines(PAGES)
    assert [(c.page, c.line) for c in got] == [(12, 2), (12, 3), (12, 4), (12, 5), (12, 6)]


def test_suggestions_are_cited_and_post_checked():
    llm = FakeLLM([reply({"tasks": [
        task(12, 2, "Check vacuum cups for wear and cracks: every 500 h", "Check vacuum cups", "inspection", 500, "hours",
             failure_mode="Cups worn"),
        task(12, 3, "Lubricate linear axis guide rails monthly", "Lubricate guide rails", "lubrication", 1, "months"),
        task(12, 4, "Replace gripper vacuum cups every 6 months", "Replace vacuum cups", "replacement", 6, "months"),
        task(12, 5, "Clean the light curtain lenses each shift", "Clean light curtain", "cleaning", 1, "shifts"),
        task(12, 6, "Inspect toothed belt tension every 2,000 operating hours", "Belt tension", "inspection", 2000,
             "hours"),
        task(12, 4, "Replace gripper vacuum cups every 6 months", "Replace cups", "replacement", 3, "months"),  # wrong
        task(12, 9, "Grease bearings every 100 h", "Grease bearings", "lubrication", 100, "hours"),             # no line
        task(30, 1, "Something", "Ghost", "other", 1, "days"),                                                   # no page
        task(12, 4, "Replace gripper vacuum cups every 6 months", "Fit compatible cups, safe to install",
             "replacement", 6, "months"),
        task(12, 4, "Replace gripper vacuum cups every 6 months", "Replace vacuum cups", "replacement", 6, "months"),
    ]})])
    out = suggest_pm_tasks(llm, PAGES, hint="Palletizing robot PX-9")
    assert out.calls == 1 and out.model == "fake-model-1" and out.input_tokens == 500
    got = {s.title: s for s in out.suggestions}
    assert list(got) == ["Check vacuum cups", "Lubricate guide rails", "Replace vacuum cups", "Clean light curtain",
                         "Belt tension"]
    assert (got["Check vacuum cups"].interval_hours, got["Check vacuum cups"].interval_days) == (500, None)
    assert got["Check vacuum cups"].failure_mode == "Cups worn"
    assert got["Lubricate guide rails"].interval_days == 30
    assert got["Replace vacuum cups"].interval_days == 180 and got["Replace vacuum cups"].kind == "replacement"
    assert got["Clean light curtain"].interval_days is None and got["Clean light curtain"].interval_hours is None
    assert got["Belt tension"].interval_hours == 2000
    s = got["Replace vacuum cups"]
    assert (s.page, s.line, s.quote, s.label) == (12, 4, "Replace gripper vacuum cups every 6 months", AI_LABEL)
    assert s.confidence <= 0.9
    reasons = sorted(d.reason for d in out.dropped)
    assert reasons == sorted(["the interval is not in the quoted line", "quote not found on the cited page",
                              "cited page is not in the manual",
                              "states compatibility or safety; only people decide that", "already suggested"])
    assert "Do NOT say whether a part is compatible" in llm.calls[0]["system"]
    prompt = llm.calls[0]["messages"][0].text
    assert "[p12 L4] Replace gripper vacuum cups every 6 months" in prompt and "Wear gloves" not in prompt


def test_malformed_reply_is_retried_once_then_counted():
    llm = FakeLLM([LLMResponse(text="not json"), LLMResponse(text="still not")])
    out = suggest_pm_tasks(llm, PAGES)
    assert out.calls == 2 and out.failed_chunks == 1 and out.suggestions == []


def test_no_interval_lines_means_no_call():
    llm = FakeLLM([])
    out = suggest_pm_tasks(llm, (PdfPage(1, ("Introduction", "Read this manual")),))
    assert out.calls == 0 and out.suggestions == []


def test_known_tasks_are_not_suggested_again_and_limits_apply():
    llm = FakeLLM([reply({"tasks": [task(12, 4, "Replace gripper vacuum cups every 6 months", "Replace vacuum cups",
                                         "replacement", 6, "months")]})])
    out = suggest_pm_tasks(llm, PAGES, known={("replace vacuum cups", 12)}, max_lines_per_call=2, max_calls=1)
    assert out.suggestions == [] and out.skipped_lines == 3
    with pytest.raises(ValueError):
        suggest_pm_tasks(llm, PAGES, max_lines_per_call=0)
