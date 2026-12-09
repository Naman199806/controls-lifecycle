"""Metering (brief 130): every call is recorded with its feature, tokens, cost and latency; the monthly budget warns
at the alert level and, once spent, the call is not made and the caller gets no generated text. FakeLLM only."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Message, ToolCall, Usage
from ai.core.metering import (
    BudgetStatus, MeteredLLM, ModelRoutes, SearchHit, UsageRecord, budget_state, fallback_from_search,
    load_routes,
)

TENANT = uuid4()
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
ASK = [Message(role="user", text="why is E21 on")]


class Sink:
    def __init__(self):
        self.rows: list[UsageRecord] = []

    def record(self, rec: UsageRecord) -> None:
        self.rows.append(rec)


class Gate:
    def __init__(self, spent, cap, alert=80):
        self.s = BudgetStatus(spent_usd=spent, cap_usd=cap, alert_at_pct=alert)

    def status(self) -> BudgetStatus:
        return self.s


def reply(text="Clear the starwheel.", model="claude-haiku-5-5", i=1000, o=200, **kw):
    return LLMResponse(text=text, usage=Usage(input_tokens=i, output_tokens=o), model=model, **kw)


class Clock:
    """Each read moves 0.25 s, so one call (two reads) measures 250 ms."""
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        self.t += 0.25
        return self.t


def metered(llm, sink, **kw):
    return MeteredLLM(llm, tenant_id=TENANT, feature=kw.pop("feature", "troubleshoot"), sink=sink,
                      clock=Clock(), now=lambda: NOW, **kw)


def test_every_call_is_recorded_with_feature_tokens_cost_and_latency():
    sink = Sink()
    llm = FakeLLM([reply(model="claude-haiku-5-5", i=1_000_000, o=100_000)])
    out = metered(llm, sink, line_id=None).complete(ASK, system="s")
    assert out.text == "Clear the starwheel." and len(llm.calls) == 1
    (r,) = sink.rows
    assert (r.tenant_id, r.feature, r.model, r.input_tokens, r.output_tokens) == (
        TENANT, "troubleshoot", "claude-haiku-5-5", 1_000_000, 100_000)
    assert r.cost_usd == pytest.approx(1.0 + 0.5)          # $1/MTok in, $5/MTok out
    assert (r.cache_hit, r.budget_fallback, r.latency_ms, r.at) == (False, False, 250, NOW)


def test_feature_name_is_required():
    for bad in ("", "   "):
        with pytest.raises(ValueError):
            MeteredLLM(FakeLLM([]), tenant_id=TENANT, feature=bad, sink=Sink())


def test_unknown_model_costs_zero_but_is_still_counted():
    sink = Sink()
    metered(FakeLLM([reply(model="mystery-1")]), sink).complete(ASK)
    assert sink.rows[0].cost_usd == 0.0 and sink.rows[0].input_tokens == 1000


def test_a_failing_sink_never_breaks_the_answer():
    class Broken:
        def record(self, rec):
            raise RuntimeError("db down")
    out = metered(FakeLLM([reply()]), Broken()).complete(ASK)
    assert out.text


def test_a_failing_provider_is_not_recorded_as_usage():
    class Boom:
        def complete(self, *a, **k):
            raise TimeoutError("provider")
    sink = Sink()
    with pytest.raises(TimeoutError):
        metered(Boom(), sink).complete(ASK)
    assert sink.rows == []


@pytest.mark.parametrize("spent,cap,alert,state", [
    (0, None, 80, "unlimited"), (10, 100, 80, "ok"), (79.99, 100, 80, "ok"), (80, 100, 80, "warn"),
    (99.99, 100, 80, "warn"), (100, 100, 80, "exhausted"), (130, 100, 80, "exhausted"),
    (0, 0, 80, "exhausted"), (50, 100, 50, "warn"),
])
def test_budget_state(spent, cap, alert, state):
    assert budget_state(spent, cap, alert) == state
    assert BudgetStatus(spent, cap, alert).state == state


def test_budget_status_percent():
    assert BudgetStatus(25, 100).pct == 25.0
    assert BudgetStatus(25, None).pct is None


def test_budget_warning_still_calls_the_model():
    sink = Sink()
    llm = FakeLLM([reply()])
    m = metered(llm, sink, gate=Gate(85, 100))
    assert m.complete(ASK).text and m.budget.state == "warn" and len(llm.calls) == 1


def test_budget_spent_falls_back_without_calling_the_model_or_generating_text():
    sink = Sink()
    llm = FakeLLM([])                                   # a call would raise AssertionError
    m = metered(llm, sink, gate=Gate(100, 100), line_id=None)
    out = m.complete(ASK)
    assert out.text == "" and out.tool_calls == [] and out.stop_reason == "budget_exhausted"
    assert llm.calls == [] and m.budget.state == "exhausted"
    (r,) = sink.rows
    assert r.budget_fallback and r.input_tokens == 0 and r.output_tokens == 0 and r.cost_usd == 0.0


def test_fallback_is_search_results_with_citations_and_no_generated_text():
    hits = [SearchHit(source_id="manual:d1:p12", title="SC-400 manual p.12", snippet="E21 Capper jam."),
            SearchHit(source_id="rung:Main/Faults:1", title="Main/Faults rung 1", snippet="XIC(Jam_PE)...")]
    fb = fallback_from_search(hits)
    assert fb.generated_text is None and [c.id for c in fb.citations] == ["manual:d1:p12", "rung:Main/Faults:1"]
    assert "budget" in fb.notice.lower() and "no ai-written answer" in fb.notice.lower()
    assert fallback_from_search([]).citations == []


def test_routing_small_for_classification_and_drafting_large_only_where_the_feature_says():
    r = ModelRoutes.default()
    assert r.model_for("nameplate") == r.tiers["small"]
    assert r.model_for("sop_draft") == r.tiers["small"]
    assert r.model_for("troubleshoot") == r.tiers["large"]
    assert r.model_for("never-heard-of-it") == r.tiers["small"]
    built = []
    client = r.client_for("troubleshoot", lambda model: built.append(model) or FakeLLM([]))
    assert built == [r.tiers["large"]] and isinstance(client, FakeLLM)


def test_routes_come_from_config(tmp_path):
    p = tmp_path / "routes.json"
    p.write_text(json.dumps({"tiers": {"small": "s-model"}, "features": {"nameplate": "large", "x": "small"}}))
    r = load_routes(p)
    assert r.model_for("x") == "s-model" and r.model_for("nameplate") == r.tiers["large"]
    assert r.model_for("sop_draft") == "s-model"            # untouched defaults stay
    p.write_text(json.dumps({"features": {"x": "huge"}}))
    with pytest.raises(ValueError):
        load_routes(p)


def test_tool_call_responses_pass_through_untouched():
    call = ToolCall(id="1", name="devices_without_spares", input={})
    out = metered(FakeLLM([reply(text="", tool_calls=[call], stop_reason="tool_use")]), Sink()).complete(ASK)
    assert out.tool_calls == [call]
