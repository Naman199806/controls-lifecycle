"""Brief 354 end to end: rules.kpi figures -> line assistant -> the API's answer. A swapped sentence never
reaches the person; the figures do, as table rows that cite their source. Scripted model, synthetic demo line."""
from __future__ import annotations

import json
import uuid

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall
from ai.features.line_assistant import ask, execute_tool
from ai.features.line_assistant.evals import demo_context
from api.routes.line_assistant import answer_out


def test_a_swapped_answer_comes_back_as_a_table_with_sources():
    ctx = demo_context()
    data, _ = execute_tool(ctx, "line_kpis", {})
    cur = data["current"]
    a, q = f"{cur['availability_pct']:g}", f"{cur['quality_pct']:g}"
    swapped = f"Availability was {q}% and quality was {a}%"
    llm = FakeLLM([LLMResponse(tool_calls=[ToolCall("1", "line_kpis", {})]),
                   LLMResponse(text=json.dumps({"summary": swapped + ".",
                                                "evidence": [{"text": swapped, "sources": [cur["source_id"]]}]}))])
    out = answer_out(uuid.uuid4(), ask(llm, ctx, "What is availability this week?")).model_dump(mode="json")

    assert swapped not in json.dumps([out["summary"], out["evidence"]])
    assert len(out["dropped"]) == 2
    rows = {e["text"].split(" · ")[0]: e for e in out["evidence"]}
    assert rows["Availability"]["text"].endswith(f": {a}%") and rows["Quality"]["text"].endswith(f": {q}%")
    cited = {c["id"] for c in out["citations"]}
    assert all(set(e["sources"]) <= cited for e in out["evidence"])
