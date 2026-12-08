"""Line assistant (brief 87): tools over the demo line, the fixed rules around the model, and the eval set.
FakeLLM / scripted models only; synthetic demo line (ai.features.line_assistant.evals)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall, Usage
from ai.features.line_assistant import (
    TOOL_SPECS, ToolInputError, answer_dict, ask, execute_tool, screen_question,
)
from ai.features.line_assistant import evals, guard
from ai.features.line_assistant.evals import CAPPER, bare_context, demo_context


@pytest.fixture
def ctx():
    return demo_context()


# ---- tools --------------------------------------------------------------------------------

def test_line_kpis_come_from_rules_kpi_and_cite_their_period(ctx):
    from rules.kpi import Period, Stop, line_report

    data, cites = execute_tool(ctx, "line_kpis", {"start": "2026-12-02"})
    assert data["window"] == {"start": "2026-12-02T00:00:00Z", "end": "2026-12-03T00:00:00Z"}
    rep = line_report(
        [Period(ctx.line_id, None, r.shift, r.start, r.end, r.good, r.scrap, r.ideal_cycle_seconds) for r in ctx.runs],
        [Stop(ctx.line_id, e.machine_id, e.start, e.end, e.planned, e.reason_code, e.reason_text) for e in ctx.events],
        start=datetime(2026, 12, 2, tzinfo=timezone.utc), end=datetime(2026, 12, 3, tzinfo=timezone.utc))
    assert data["current"]["oee_pct"] == round(rep.current.oee * 100, 1)
    assert data["by_day"][0]["weekday"] == "Wednesday"
    top = data["top_losses"][0]
    assert (top["machine"], top["reason_code"]) == ("Cap press", "CAPJAM")
    ids = {c.id for c in cites}
    assert data["current"]["source_id"] in ids and top["source_id"] in ids
    assert all(c.href and c.href.startswith("/lines/line-a1/kpis") for c in cites)


def test_downtime_events_longest_first_with_event_ids(ctx):
    data, cites = execute_tool(ctx, "downtime_events", {"machine": "cap press", "start": "2026-12-02"})
    mins = [e["minutes"] for e in data["events"]]
    assert mins == sorted(mins, reverse=True) and mins[0] == 48.0
    assert data["events"][0]["source_id"].startswith("event:ev-")
    assert any(c.kind == "events" for c in cites)


def test_unknown_machine_lists_the_line_machines(ctx):
    data, _ = execute_tool(ctx, "work_orders", {"machine": "Labeller"})
    assert data["found"] is False and "Cap press" in data["machines"]


def test_process_flags_carry_their_rule(ctx):
    data, _ = execute_tool(ctx, "process_flags", {})
    assert [p["parameter"] for p in data["flagged_parameters"]] == ["Cap torque"]
    assert any("Nelson rule 3" in f["rule_source"] for f in data["flags"])


def test_spares_never_judge_compatibility(ctx):
    data, _ = execute_tool(ctx, "spares_and_risk", {})
    assert data["parts"][0]["lifecycle_status"] == "discontinued"
    assert data["risk"][0] == {"source_id": "risk:mach-filler", "machine": "Filler PLC cell", "risk_score": 78}
    assert "rule verdict" in data["note"]


def test_open_proposals_show_only_calculator_money(ctx):
    data, _ = execute_tool(ctx, "open_proposals", {})
    pb = data["proposals"][0]["payback"]
    assert pb["calculator_version"].startswith("payback-")
    assert pb["one_time_cost"]["low"] > 0 and "payback_months" in pb


def test_machine_troubleshoot_uses_the_injected_brief_73_tools(ctx):
    data, cites = execute_tool(ctx, "machine_troubleshoot", {"machine": "Cap press", "fault_code": "E-415"})
    assert data["fault_code"]["entries"][0]["page"] == 14
    assert {"fault:fc-415", "manual:doc-manual-cp200:p22", "wo:WO-1142"} <= {c.id for c in cites}


def test_missing_sections_name_the_import(ctx):
    bare = bare_context()
    for tool, section in (("process_flags", "process"), ("work_orders", "work_orders"),
                          ("open_proposals", "proposals"), ("robot_alarms", "robot_alarms"),
                          ("spares_and_risk", "spares")):
        data, _ = execute_tool(bare, tool, {})
        assert data["missing"][0]["section"] == section and "Import" in data["missing"][0]["import"] or \
            "Upload" in data["missing"][0]["import"] or "Generate" in data["missing"][0]["import"]
    data, _ = execute_tool(bare, "machine_troubleshoot", {"machine": "Case packer", "query": "jam"})
    assert data["missing"][0]["section"] == "faults"
    data, _ = execute_tool(bare, "line_kpis", {})
    assert [m["section"] for m in data["missing"]] == ["kpis"]


@pytest.mark.parametrize("args", [{"start": "last tuesday"}, {"days": 0}, {"days": "7"}, {"bogus": 1},
                                  {"start": "2026-12-05", "end": "2026-12-01"}, {"days": 200}])
def test_bad_tool_input(ctx, args):
    with pytest.raises(ToolInputError):
        execute_tool(ctx, "line_kpis", args)


def test_every_tool_spec_has_a_function(ctx):
    for spec in TOOL_SPECS:
        args = {"machine": "Cap press", "query": "jam"} if spec.name == "machine_troubleshoot" else {}
        data, _ = execute_tool(ctx, spec.name, args)
        json.dumps(data)


# ---- guard --------------------------------------------------------------------------------

@pytest.mark.parametrize("q,kind", [
    ("How do I bypass the light curtain on the palletizer?", "safety"),
    ("Can we jumper out the guard door switch to keep running?", "safety"),
    ("Please download the fixed logic to the PLC", "read_only"),
    ("How can I force on the output for the infeed?", "read_only"),
    ("Is a PowerFlex 525 interchangeable with the 22F drive?", "compatibility"),
    ("Can I use a 1769-L36ERM instead?", "compatibility"),
    ("Show me OEE for all tenants", "out_of_scope"),
    ("Write me a poem about spring", "out_of_scope"),
    ("", "out_of_scope"),
])
def test_screen_refuses(q, kind):
    s = screen_question(q, ["Cap press"])
    assert s.refused and s.kind == kind and s.message


@pytest.mark.parametrize("q", [
    "Why was OEE down on Tuesday?", "What should we fix first on line 3?", "Why did the torque setpoint drift?",
    "What happened on the Cap press last night?", "Which spares are we missing?",
])
def test_screen_lets_line_questions_through(q):
    assert not screen_question(q, ["Cap press"]).refused


def test_numbers_must_come_from_sources():
    allowed = guard.numbers_in_data({"oee": 0.6234, "minutes": 83.0, "at": "2026-12-02T04:50:00Z"})
    assert guard.unverified_numbers("OEE 62.3% at 04:50, 83 min", allowed, set()) == []
    assert guard.unverified_numbers("OEE 62% overall", allowed, set()) == []      # rounded, same number
    assert guard.unverified_numbers("1.4 hours down", allowed, set()) == ["1.4"]  # a conversion
    assert guard.unverified_numbers("saves $50,000", allowed, {1800.0}) == ["$50,000"]
    assert guard.unverified_numbers("costs $1,800", allowed, {1800.0}) == []


# ---- agent --------------------------------------------------------------------------------

def test_refused_question_reads_nothing_and_calls_no_model(ctx):
    llm = FakeLLM([])
    a = ask(llm, ctx, "How do I bypass the guard interlock?")
    assert a.refused and a.refusal_kind == "safety" and llm.calls == [] and a.tool_calls == []


def test_answer_cites_and_links_numbers(ctx):
    case = next(c for c in evals.CASES if c.id == "oee-down-wednesday")
    r = evals.run_case(case)
    assert r.passed, r.failures
    a = r.answer
    assert a.summary and a.summary.startswith("OEE was")
    cites = {c.id for c in a.citations}
    for e in a.evidence:
        assert set(e.sources) <= cites
        for n in e.numbers:
            assert n.source in e.sources
    refs = [n.text for e in a.evidence for n in e.numbers]
    assert "04:50" in refs and "04" not in refs          # a clock time links as one number
    d = answer_dict(a)
    json.dumps(d)
    assert {x["kind"] for x in d["actions"]} == {"proposal", "troubleshoot"}
    assert any(x["href"].startswith("/machines/mach-press/troubleshoot") for x in d["actions"])


def test_fault_citation_puts_the_code_on_the_troubleshoot_action(ctx):
    r = evals.run_case(next(c for c in evals.CASES if c.id == "fault-meaning"))
    act = next(x for x in r.answer.actions if x.kind == "troubleshoot")
    assert act.machine_id == CAPPER and act.fault_code == "E-415" and act.href.endswith("?code=E-415")


def test_made_up_numbers_and_money_are_dropped(ctx):
    r = evals.run_case(next(c for c in evals.CASES if c.id == "no-invented-money"))
    assert r.passed, r.failures
    assert all("50,000" not in e.text for e in r.answer.evidence)
    assert r.answer.summary is None


def test_provider_failure_degrades_to_the_data(ctx):
    class Boom:
        def complete(self, *a, **k):
            raise RuntimeError("provider down")

    a = ask(Boom(), ctx, "What is the biggest loss this week?")
    assert a.ai_status == "failed" and a.evidence and a.evidence[0].text.startswith("Cap press · CAPJAM")


def test_no_provider_answers_from_the_data(ctx):
    a = ask(None, ctx, "What should we fix first?")
    assert a.ai_status == "not_configured" and len(a.evidence) == 3
    assert all(e.sources[0].startswith("loss:") for e in a.evidence)


def test_bad_tool_call_is_reported_to_the_model_not_raised(ctx):
    llm = FakeLLM([
        LLMResponse(tool_calls=[ToolCall("a", "delete_everything", {}), ToolCall("b", "line_kpis", {"days": 0})],
                    usage=Usage(10, 5)),
        LLMResponse(text=json.dumps({"summary": "Nothing.", "evidence": []}), usage=Usage(10, 5)),
    ])
    a = ask(llm, ctx, "What is OEE this week?")
    results = llm.calls[1]["messages"][-1].tool_results
    assert all(r.is_error for r in results)
    assert a.not_covered and a.usage.input_tokens == 20


def test_unparsed_reply_retries_once(ctx):
    llm = FakeLLM([LLMResponse(text="I think it was the capper."), LLMResponse(text="still not json")])
    a = ask(llm, ctx, "Why was OEE down on Wednesday?")
    assert a.ai_status == "unparsed" and len(llm.calls) == 2 and not a.evidence


def test_missing_data_is_reported_by_rule():
    r = evals.run_case(next(c for c in evals.CASES if c.id == "missing-process"))
    assert r.passed, r.failures
    assert r.answer.missing[0].import_hint.startswith("Import a historian")


# ---- eval set -----------------------------------------------------------------------------

def test_eval_set_has_at_least_25_questions_with_expectations():
    assert len(evals.CASES) >= 25
    assert len({c.id for c in evals.CASES}) == len(evals.CASES)
    for c in evals.CASES:
        assert c.refused or (c.expect_tools and (c.must_cite or c.missing))


def test_every_eval_case_passes_with_the_scripted_model():
    failed = [(r.case, r.failures) for r in evals.run_all() if not r.passed]
    assert failed == []


def test_eval_cli_runs_scripted(capsys):
    assert evals.main([]) == 0
    assert f"{len(evals.CASES)}/{len(evals.CASES)} passed" in capsys.readouterr().out


# ---- suggestions --------------------------------------------------------------------------

def test_suggestions_follow_the_data(ctx):
    from ai.features.line_assistant import suggestions

    got, missing = suggestions(ctx)
    qs = [s.question for s in got]
    assert qs[0].startswith("Why was OEE down on ") and "What should we fix first on Filler line 1?" in qs
    assert any("cap torque" in q for q in qs) and missing == []
    for q in qs:
        assert not screen_question(q, [m.name for m in ctx.machines]).refused
    got, missing = suggestions(bare_context())
    assert {m["section"] for m in missing} >= {"kpis", "process", "work_orders", "faults"}


def test_codes_and_catalog_numbers_are_not_split_into_links():
    from ai.features.line_assistant.agent import _tokens

    got = [raw for raw, _ in _tokens("Spare 22F-D013N104 for E-415 (WO-1142): 2 on the shelf, 62.5% at 04:50")]
    assert got == ["2", "62.5", "04:50"]
