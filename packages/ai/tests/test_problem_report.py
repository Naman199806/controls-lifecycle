"""ai.features.problem_report (brief 89): draft disciplines from the incident log, cited; suggest causes.
FakeLLM only, synthetic incident."""
from __future__ import annotations

import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.problem_report import (
    AI_LABEL, Fact, IncidentFacts, draft_report, fields_for, suggest_causes,
)

FACTS = IncidentFacts(
    incident_id="inc-1", title="Palletizer drops cartons", machine_name="Palletizing robot", fault_code="E-101",
    facts=(
        Fact("incident", "incident", "Incident: Palletizer drops cartons", "Severity 2, started 2026-11-20 02:10"),
        Fact("ev:1", "event", "Observation", "Cartons fall at the place position", ts="2026-11-20T02:12:00Z"),
        Fact("ev:2", "event", "Check: worked", "Vacuum at gripper 0.2 bar, expected 0.6", ts="2026-11-20T02:30:00Z"),
        Fact("ev:3", "event", "Part used", "Vacuum cup set VC-40 fitted", ts="2026-11-20T02:50:00Z"),
        Fact("act:1", "action", "Containment: fit the spare cup set", "done"),
        Fact("downtime", "downtime", "Downtime", "40 min unplanned"),
    ))


def reply(obj, model="fake-model-1"):
    return LLMResponse(text=json.dumps(obj), model=model, usage=Usage(900, 200))


def test_fields_for_the_ai_skip_closure_and_team():
    assert fields_for("3d") == {"D1": ["what", "where", "when", "how_much"], "D2": ["containment"],
                                "D3": ["root_cause", "corrective_action", "verification"]}
    got = fields_for("8d")
    assert "D1" not in got and "D8" not in got and got["D4"] == ["occurrence_root_cause", "escape_root_cause"]


def test_draft_keeps_only_cited_fields_and_drops_the_rest():
    llm = FakeLLM([reply({"disciplines": {
        "D1": {"what": {"text": "Cartons fall at the place position", "cites": ["ev:1"]},
               "how_much": {"text": "40 min unplanned downtime", "cites": ["downtime", "ev:99"]},
               "where": {"text": "Somewhere on line 4", "cites": []}},                 # uncited: dropped
        "D2": {"containment": {"text": "Spare cup set fitted", "cites": ["act:1", "ev:3"]}},
        "D3": {"root_cause": {"text": "Low vacuum at the gripper (0.2 bar)", "cites": ["ev:2"]},
               "corrective_action": {"text": "Fit cup set VC-40, it is compatible and safe to install",
                                     "cites": ["ev:3"]},                               # compat claim: dropped
               "verification": "plain string"},                                         # wrong shape: dropped
        "D7": {"pm_change": {"text": "x", "cites": ["ev:1"]}},                          # not in a 3D: dropped
    }})])
    d = draft_report(llm, FACTS, "3d")
    assert d.ai_status == "ok" and d.model == "fake-model-1" and d.label == AI_LABEL
    assert d.disciplines["D1"]["what"].text == "Cartons fall at the place position"
    assert d.disciplines["D1"]["what"].cites == ("ev:1",)
    assert d.disciplines["D1"]["how_much"].cites == ("downtime",)            # unknown id ev:99 removed
    assert "where" not in d.disciplines["D1"]
    assert d.disciplines["D2"]["containment"].cites == ("act:1", "ev:3")
    assert set(d.disciplines["D3"]) == {"root_cause"}
    reasons = {(x.discipline, x.field): x.reason for x in d.dropped}
    assert "cites no" in reasons[("D1", "where")]
    assert "compatible" in reasons[("D3", "corrective_action")]
    assert ("D3", "verification") in reasons and ("D7", "pm_change") in reasons
    prompt = llm.calls[0]["messages"][0].text
    assert "[ev:2]" in prompt and "E-101" in prompt and "D3" in prompt
    assert "never invent" in llm.calls[0]["system"].lower()


def test_draft_drops_safety_bypass_and_controller_writes():
    llm = FakeLLM([reply({"disciplines": {"D3": {
        "root_cause": {"text": "Bypass the light curtain to keep running", "cites": ["ev:1"]},
        "corrective_action": {"text": "Download the fixed program to the PLC", "cites": ["ev:2"]}}}})])
    d = draft_report(llm, FACTS, "3d")
    assert d.disciplines == {} and len(d.dropped) == 2


def test_draft_without_provider_or_on_failure_is_empty():
    d = draft_report(None, FACTS, "8d")
    assert d.ai_status == "not_configured" and d.disciplines == {}

    class Boom:
        def complete(self, *a, **k):
            raise TimeoutError("slow")

    assert draft_report(Boom(), FACTS, "3d").ai_status == "failed"
    bad = FakeLLM([LLMResponse(text="not json", model="m", usage=Usage(1, 1))] * 2)
    d = draft_report(bad, FACTS, "3d")
    assert d.ai_status == "failed" and len(bad.calls) == 2


def test_draft_with_no_events_does_not_call_the_model():
    llm = FakeLLM([])
    d = draft_report(llm, IncidentFacts("inc-2", "Empty", None, None, ()), "3d")
    assert d.ai_status == "no_evidence" and d.disciplines == {} and llm.calls == []


def test_suggest_causes_six_m_cited_and_bounded():
    past = (Fact("report:r1", "report", "Approved 3D: worn vacuum cups (material)", "Root cause confirmed"),
            Fact("manual:p12", "manual", "Robot manual p12: E-101", "Vacuum below threshold: check cups and filter"))
    llm = FakeLLM([reply({"causes": [
        {"category": "material", "text": "Vacuum cups worn past their life", "cites": ["report:r1", "ev:2"]},
        {"category": "machine", "text": "Clogged vacuum filter", "cites": ["manual:p12"]},
        {"category": "money", "text": "Budget cuts", "cites": ["ev:1"]},                    # not a 6M: dropped
        {"category": "method", "text": "Operators skip the check", "cites": []},           # uncited: dropped
        {"category": "machine", "text": "Clogged vacuum filter", "cites": ["manual:p12"]},  # duplicate
    ]})])
    got = suggest_causes(llm, "Cartons drop at the place position", FACTS.facts + past)
    assert got.ai_status == "ok"
    assert [(c.category, c.text) for c in got.causes] == [
        ("material", "Vacuum cups worn past their life"), ("machine", "Clogged vacuum filter")]
    assert [f.id for f in got.causes[0].cites] == ["report:r1", "ev:2"]
    assert len(got.dropped) == 3
    assert "suggest" in llm.calls[0]["system"].lower()


def test_suggest_causes_without_provider():
    assert suggest_causes(None, "x", FACTS.facts).ai_status == "not_configured"
