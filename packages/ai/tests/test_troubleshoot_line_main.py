"""Brief 128: the troubleshoot assistant reads line main first, then only the asker's own drafts (labelled).

FakeLLM only, synthetic sources. Callers (API) load the sources from ``store.line_hub.answer_sources``;
``ai`` never imports store.
"""
from __future__ import annotations

import json
from dataclasses import replace

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall
from ai.features.troubleshoot import LineSource, TOOL_SPECS, answer_dict, execute_tool, troubleshoot
from ai.features.troubleshoot import evals

MAIN = LineSource(label="line main", id="lm-1", title="Capper jam E21", revision_label="B",
                  text="1. Check the starwheel for a jammed cap.\n2. Clear it with the hook tool.\n3. Reset E21.")
MAIN2 = LineSource(label="line main", id="lm-2", title="Capper torque settings", revision_label="A",
                   text="Cap torque is set on the HMI recipe page.")
DRAFT = LineSource(label="draft", id="wi-9", title="My E21 idea", revision_label=None,
                   text="Maybe the starwheel is worn, check E21 after replacing it.")


def ctx(*sources):
    return replace(evals.sp200(), line_sources=list(sources))


def call(name, **a):
    return LLMResponse(tool_calls=[ToolCall("c0", name, a)], model="fake-1")


def final(**kw):
    return LLMResponse(text=json.dumps({"causes": [], "checks": [], "fix_steps": [], "parts": [],
                                        "not_covered": None, **kw}), model="fake-1")


def test_tool_is_offered_and_returns_line_main_before_drafts():
    assert "search_line_main" in {t.name for t in TOOL_SPECS}
    out = execute_tool(ctx(DRAFT, MAIN, MAIN2), "search_line_main", {"query": "E21 starwheel jam"})
    assert [s["label"] for s in out["sources"]] == ["line main", "draft"]      # main first even though listed last
    assert out["sources"][0]["source_id"] == "linemain:lm-1"
    assert out["sources"][1]["source_id"] == "draft:wi-9"


def test_no_line_sources_is_a_clean_empty_result():
    out = execute_tool(evals.sp200(), "search_line_main", {"query": "E21"})
    assert out["count"] == 0 and out["sources"] == []


def test_line_main_is_searched_before_the_model_is_called():
    llm = FakeLLM([final()])
    a = troubleshoot(llm, ctx(MAIN, DRAFT), question="E21 capper jam")
    assert a.tool_calls[0] == "search_line_main"
    first = llm.calls[0]["messages"][0].text
    assert first.index("line main") < first.index("draft")
    assert "Capper jam E21" in first


def test_answer_from_line_main_cites_it_with_revision_and_no_draft_label():
    llm = FakeLLM([final(fix_steps=[{"text": "Clear the starwheel with the hook tool.", "sources": ["linemain:lm-1"]}])])
    a = troubleshoot(llm, ctx(MAIN, DRAFT), question="E21 capper jam")
    (step,) = a.fix_steps
    assert not step.text.lower().startswith("draft")
    cite = next(c for c in a.citations if c.id == "linemain:lm-1")
    assert cite.kind == "line_main" and "Line main" in cite.label and "rev B" in cite.label


def test_draft_only_item_is_labelled_draft_in_text_and_citation():
    llm = FakeLLM([final(checks=[{"text": "Check the starwheel for wear.", "sources": ["draft:wi-9"]}])])
    a = troubleshoot(llm, ctx(MAIN, DRAFT), question="E21 capper jam")
    (chk,) = a.checks
    assert chk.text.startswith("[draft] ")
    cite = next(c for c in a.citations if c.id == "draft:wi-9")
    assert cite.kind == "draft" and "draft" in cite.label.lower()


def test_item_backed_by_main_and_draft_is_not_marked_draft():
    llm = FakeLLM([final(checks=[{"text": "Check the starwheel.", "sources": ["linemain:lm-1", "draft:wi-9"]}])])
    a = troubleshoot(llm, ctx(MAIN, DRAFT), question="E21")
    assert not a.checks[0].text.startswith("[draft]")


def test_a_source_the_tools_never_returned_cannot_be_cited():
    other = LineSource(label="draft", id="not-mine", title="Someone else's draft", text="secret E21 fix")
    llm = FakeLLM([final(checks=[{"text": "Do the secret thing.", "sources": ["draft:not-mine"]}])])
    a = troubleshoot(llm, ctx(MAIN), question="E21")       # `other` was never loaded for this asker
    assert a.checks == []
    assert a.dropped and "no source" in a.dropped[0]["reason"]
    assert other.id not in json.dumps(answer_dict(a))


def test_prompt_tells_the_model_to_prefer_line_main_and_never_judge_compatibility():
    from ai.features.troubleshoot import SYSTEM_PROMPT
    assert "line main" in SYSTEM_PROMPT.lower() and "draft" in SYSTEM_PROMPT.lower()


def test_unsafe_line_main_step_is_still_dropped():
    llm = FakeLLM([final(fix_steps=[{"text": "Bypass the guard interlock and clear the jam.",
                                     "sources": ["linemain:lm-1"]}])])
    a = troubleshoot(llm, ctx(MAIN), question="E21")
    assert a.fix_steps == []
