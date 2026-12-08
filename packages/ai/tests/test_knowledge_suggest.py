"""Knowledge suggestions (brief 106): cited proposals for a machine's knowledge page. FakeLLM only, no network."""
from __future__ import annotations

import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.knowledge_suggest import KnowledgeContext, Source, suggest_updates

SOURCES = (
    Source(key="incident:11", kind="incident", label="Infeed jams (fault E-12)", text="Fixed by: replaced cam follower"),
    Source(key="report:22", kind="report", label="8D: infeed jams", text="Root cause: cam wear past limit"),
    Source(key="work_order:33", kind="work_order", label="Work order", text="Adjust infeed guide to 0.3 mm"),
)


def ctx(**kw):
    d = dict(machine="Cartoner 2", sections={"known_issues": "- Glue nozzle clogs on Mondays", "settings": ""},
             sources=SOURCES)
    d.update(kw)
    return KnowledgeContext(**d)


def reply(obj):
    return LLMResponse(text=json.dumps(obj), model="fake-1", usage=Usage(500, 120))


def test_cited_suggestions_are_kept_and_mapped_to_source_keys():
    llm = FakeLLM([reply({"suggestions": [
        {"section": "known_issues", "text": "Cam wear causes infeed jams; fixed by replacing the cam follower",
         "cites": ["S1", "S2"]},
        {"section": "settings", "text": "Infeed guide gap 0.3 mm", "cites": ["S3"]},
    ]})])
    r = suggest_updates(llm, ctx())
    assert r.ai_status == "ok" and r.model == "fake-1" and len(r.suggestions) == 2
    s = r.suggestions[0]
    assert s.section == "known_issues" and s.source_keys == ("incident:11", "report:22")
    assert s.source_key == "incident:11+report:22"
    prompt = llm.calls[0]["messages"][0].text
    assert "[S1] incident" in prompt and "Glue nozzle" in prompt
    assert "never" in llm.calls[0]["system"].lower()


def test_post_checks_drop_uncited_unsafe_duplicate_and_unknown_sections():
    llm = FakeLLM([reply({"suggestions": [
        {"section": "known_issues", "text": "Infeed jams are common", "cites": []},
        {"section": "known_issues", "text": "Infeed jams are common", "cites": ["S9"]},
        {"section": "tips", "text": "Bypass the door interlock to clear jams faster", "cites": ["S1"]},
        {"section": "tips", "text": "The SKF bearing is a compatible drop-in replacement", "cites": ["S1"]},
        {"section": "tips", "text": "Download the new recipe to the PLC", "cites": ["S3"]},
        {"section": "gossip", "text": "Ask Bob", "cites": ["S1"]},
        {"section": "known_issues", "text": "Glue nozzle clogs on Mondays", "cites": ["S1"]},
        {"section": "settings", "text": "Infeed guide gap 0.3 mm", "cites": ["S3"]},
    ]})])
    r = suggest_updates(llm, ctx())
    assert [s.text for s in r.suggestions] == ["Infeed guide gap 0.3 mm"]
    reasons = " | ".join(r.dropped)
    for word in ("cites no source", "interlock", "compatible", "read-only", "unknown section", "already on the page"):
        assert word in reasons


def test_no_provider_no_sources_and_failures():
    assert suggest_updates(None, ctx()).ai_status == "not_configured"
    assert suggest_updates(FakeLLM([]), ctx(sources=())).ai_status == "no_sources"
    bad = FakeLLM([LLMResponse(text="nope", model="m", usage=Usage(1, 1)),
                   LLMResponse(text="still nope", model="m", usage=Usage(1, 1))])
    r = suggest_updates(bad, ctx())
    assert r.ai_status == "failed" and r.usage.input_tokens == 2

    class Down:
        def complete(self, *a, **k):
            raise TimeoutError("provider down")
    assert suggest_updates(Down(), ctx()).ai_status == "failed"


def test_skips_sources_already_proposed():
    llm = FakeLLM([reply({"suggestions": []})])
    r = suggest_updates(llm, ctx(skip_keys=frozenset({"incident:11", "report:22", "work_order:33"})))
    assert r.ai_status == "no_sources" and llm.calls == []
