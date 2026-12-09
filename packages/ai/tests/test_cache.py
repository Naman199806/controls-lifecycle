"""Answer cache (brief 130): a repeat question is free while its sources are unchanged; a new source revision, another
tenant, or another feature never gets the old answer. FakeLLM only."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from ai.core.cache import CachedLLM, InMemoryAnswerCache, SourceRef, cache_key, normalize_question
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Message, ToolCall, Usage
from ai.core.metering import BudgetStatus, MeteredLLM, UsageRecord

A, B = uuid4(), uuid4()
NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)
MANUAL = SourceRef("manual:d1:p12", "rev-3")


class Sink:
    def __init__(self):
        self.rows: list[UsageRecord] = []

    def record(self, rec):
        self.rows.append(rec)


class Gate:
    def __init__(self, spent, cap):
        self.s = BudgetStatus(spent, cap)

    def status(self):
        return self.s


def reply(text="Clear the starwheel."):
    return LLMResponse(text=text, usage=Usage(1000, 200), model="claude-haiku-5-5")


def stack(llm, cache, sink, tenant=A, feature="troubleshoot", gate=None):
    return CachedLLM(MeteredLLM(llm, tenant_id=tenant, feature=feature, sink=sink, gate=gate, now=lambda: NOW), cache)


def ask(c, q="Why is E21 on?", sources=(MANUAL,)):
    return c.complete_cached([Message(role="user", text=q)], question=q, sources=list(sources))


def test_question_normalisation():
    assert normalize_question("  Why   is E21 ON?? ") == normalize_question("why is e21 on")


def test_key_changes_with_feature_question_or_source_revision_not_with_source_order():
    s2 = SourceRef("rung:Main/Faults:1", "rev-9")
    k = cache_key(A, "troubleshoot", "why e21", [MANUAL, s2])
    assert k == cache_key(A, "troubleshoot", "Why E21?", [s2, MANUAL])
    assert k != cache_key(A, "voice", "why e21", [MANUAL, s2])
    assert k != cache_key(A, "troubleshoot", "why e22", [MANUAL, s2])
    assert k != cache_key(A, "troubleshoot", "why e21", [SourceRef("manual:d1:p12", "rev-4"), s2])
    assert k != cache_key(B, "troubleshoot", "why e21", [MANUAL, s2])
    assert k != cache_key(A, "troubleshoot", "why e21", [MANUAL])


def test_repeat_question_is_a_free_cache_hit_recorded_as_such():
    sink, cache = Sink(), InMemoryAnswerCache()
    llm = FakeLLM([reply()])
    c = stack(llm, cache, sink)
    first, second = ask(c), ask(c, "why is e21 on")
    assert first.text == second.text and len(llm.calls) == 1
    miss, hit = sink.rows
    assert not miss.cache_hit and miss.cost_usd > 0
    assert hit.cache_hit and hit.cost_usd == 0.0 and hit.input_tokens == 0 and hit.feature == "troubleshoot"


def test_cache_entry_dies_when_a_source_revision_changes():
    sink, cache = Sink(), InMemoryAnswerCache()
    llm = FakeLLM([reply("old answer"), reply("new answer")])
    c = stack(llm, cache, sink)
    assert ask(c).text == "old answer"
    assert ask(c, sources=[SourceRef("manual:d1:p12", "rev-4")]).text == "new answer"
    assert len(llm.calls) == 2 and [r.cache_hit for r in sink.rows] == [False, False]
    assert ask(c, sources=[SourceRef("manual:d1:p12", "rev-4")]).text == "new answer"   # and the new one caches
    assert len(llm.calls) == 2


def test_never_served_across_tenants():
    cache, sink = InMemoryAnswerCache(), Sink()
    la, lb = FakeLLM([reply("tenant A's answer")]), FakeLLM([reply("tenant B's answer")])
    assert ask(stack(la, cache, sink, tenant=A)).text == "tenant A's answer"
    assert ask(stack(lb, cache, sink, tenant=B)).text == "tenant B's answer"
    assert len(lb.calls) == 1
    assert ask(stack(FakeLLM([]), cache, sink, tenant=A)).text == "tenant A's answer"   # A still hits its own
    assert {r.tenant_id for r in sink.rows} == {A, B}


def test_feature_is_part_of_the_key():
    cache, sink = InMemoryAnswerCache(), Sink()
    ask(stack(FakeLLM([reply("t")]), cache, sink, feature="troubleshoot"))
    other = FakeLLM([reply("v")])
    assert ask(stack(other, cache, sink, feature="voice")).text == "v" and len(other.calls) == 1


def test_no_sources_means_nothing_to_invalidate_on_so_nothing_is_cached():
    cache, sink = InMemoryAnswerCache(), Sink()
    llm = FakeLLM([reply("a"), reply("b")])
    c = stack(llm, cache, sink)
    assert ask(c, sources=[]).text == "a" and ask(c, sources=[]).text == "b" and len(llm.calls) == 2


def test_tool_calls_and_fallbacks_are_never_cached():
    cache, sink = InMemoryAnswerCache(), Sink()
    call = ToolCall(id="1", name="t", input={})
    llm = FakeLLM([LLMResponse(tool_calls=[call], stop_reason="tool_use", usage=Usage(5, 5), model="claude-haiku-5-5"),
                   reply("real")])
    c = stack(llm, cache, sink)
    assert ask(c).tool_calls == [call]
    assert ask(c).text == "real" and len(llm.calls) == 2
    spent = stack(FakeLLM([]), InMemoryAnswerCache(), Sink(), gate=Gate(100, 100))
    assert ask(spent).stop_reason == "budget_exhausted"
    assert ask(spent).stop_reason == "budget_exhausted"


def test_a_cache_hit_is_still_served_when_the_budget_is_spent():
    cache, sink = InMemoryAnswerCache(), Sink()
    ask(stack(FakeLLM([reply()]), cache, sink))
    out = ask(stack(FakeLLM([]), cache, sink, gate=Gate(100, 100)))
    assert out.text == "Clear the starwheel." and sink.rows[-1].cache_hit and not sink.rows[-1].budget_fallback


def test_entries_expire_and_the_cache_is_bounded_per_tenant():
    now = [1000.0]
    cache = InMemoryAnswerCache(max_entries_per_tenant=2, ttl_seconds=60, clock=lambda: now[0])
    cache.put(A, "k1", reply("1"))
    cache.put(A, "k2", reply("2"))
    cache.put(A, "k3", reply("3"))
    assert cache.get(A, "k1") is None and cache.get(A, "k3").text == "3"        # oldest dropped
    cache.put(B, "k1", reply("b"))
    assert cache.get(A, "k3").text == "3" and cache.get(B, "k1").text == "b"     # B did not evict A
    now[0] += 61
    assert cache.get(A, "k3") is None


def test_cached_copy_is_not_mutable_through_the_caller():
    cache, sink = InMemoryAnswerCache(), Sink()
    c = stack(FakeLLM([reply()]), cache, sink)
    ask(c).text = "tampered"
    assert ask(c).text == "Clear the starwheel."
