"""ai.features.sop (brief 95): draft an SOP / OPL from a resolved incident or approved report, cited.
FakeLLM only, synthetic incident."""
from __future__ import annotations

import json

from rules.sop import SopDoc, check_sop

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.sop import AI_LABEL, Fact, SopFacts, draft_sop

FACTS = SopFacts(
    title="Palletizer drops cartons", machine_name="Palletizing robot", fault_code="E-101",
    facts=(
        Fact("incident", "incident", "Incident: Palletizer drops cartons", "resolved; fix: replaced worn cups"),
        Fact("ev:1", "event", "Observation", "Cartons fall at the place position"),
        Fact("ev:2", "event", "Check: worked", "Locked out the cell and bled the air before touching the gripper"),
        Fact("ev:3", "event", "Part used", "Vacuum cup set VC-40 fitted"),
        Fact("ev:4", "event", "Check: worked", "Vacuum 0.6 bar after the change"),
        Fact("photo:e5", "photo", "Photo", "Cracked cup lip", ref="inc-1/e5"),
        Fact("report:r1", "report", "Approved 8D: root cause", "Cups worn past their life"),
    ))


def reply(obj, model="fake-model-1"):
    return LLMResponse(text=json.dumps(obj), model=model, usage=Usage(800, 300))


def test_draft_keeps_cited_items_drops_unsafe_and_uncited():
    llm = FakeLLM([reply({"sop": {
        "title": {"text": "Change the gripper vacuum cups", "cites": ["report:r1"]},
        "hazards": [{"kind": "pneumatic", "text": "Stored air in the gripper", "cites": ["ev:2"]},
                    {"kind": "laser", "text": "Something odd", "cites": ["ev:2"]},           # unknown kind -> other
                    {"kind": "electrical", "text": "Live panel", "cites": []}],               # uncited: dropped
        "ppe": [{"text": "Safety glasses", "cites": ["ev:2"]}],
        "tools": [{"text": "Cup removal tool", "cites": ["ev:3"]}],
        "steps": [
            {"kind": "isolate", "text": "Lock out the cell and bleed the air", "cites": ["ev:2"]},
            {"kind": "hands_on", "text": "Fit cup set VC-40", "cites": ["ev:3"], "photo": "photo:e5"},
            {"kind": "hands_on", "text": "Jumper the door interlock to jog the arm", "cites": ["ev:2"]},
            {"kind": "hands_on", "text": "Cup set VC-40 is compatible and safe to install", "cites": ["ev:3"]},
            {"kind": "verify", "text": "Download the vacuum setpoint to the PLC", "cites": ["ev:4"]},
            {"kind": "verify", "text": "Vacuum reads 0.6 bar", "cites": ["ev:4", "ev:99"], "photo": "ev:1"},
            {"kind": "dance", "text": "x", "cites": ["ev:1"]},
        ],
        "cautions": [{"text": "Support the arm before bleeding air", "cites": ["ev:2"]}],
        "key_point": {"text": "ignored for an SOP", "cites": ["ev:1"]},
    }})])
    d = draft_sop(llm, FACTS, "sop")
    assert d.ai_status == "ok" and d.label == AI_LABEL and d.model == "fake-model-1"
    doc = SopDoc.model_validate(d.doc)
    assert d.title == "Change the gripper vacuum cups"
    assert [h.kind for h in doc.hazards] == ["pneumatic", "other"]
    assert [s.kind for s in doc.steps] == ["isolate", "hands_on", "verify"]
    assert [s.id for s in doc.steps] == ["s1", "s2", "s3"]
    assert doc.steps[1].photo.event_id == "e5" and doc.steps[1].photo.incident_id == "inc-1"
    assert doc.steps[2].photo is None and doc.steps[2].cites == ["ev:4"]          # unknown id and non-photo removed
    assert doc.key_point == "" and doc.parts == []                                  # parts come from the record
    assert d.items["steps[1]"] == ["ev:3"] and d.items["hazards[0]"] == ["ev:2"]
    reasons = " | ".join(f"{x.path}: {x.reason}" for x in d.dropped)
    assert "guard" in reasons and "compatible" in reasons and "controller" in reasons
    assert "cites no" in reasons and "not a step kind" in reasons
    res = check_sop(doc)                                       # the rules still decide: no restore is a warning
    assert res.ready and {i.code for i in res.issues} == {"no_restore"}
    system = llm.calls[0]["system"]
    assert "lock" in system.lower() and "never" in system.lower()
    prompt = llm.calls[0]["messages"][0].text
    assert "[photo:e5]" in prompt and "Kind: SOP" in prompt


def test_opl_keeps_one_picture_and_a_few_steps():
    steps = [{"kind": "inspect", "text": f"Look {i}", "cites": ["ev:1"]} for i in range(8)]
    llm = FakeLLM([reply({"sop": {"key_point": {"text": "Change all four cups together", "cites": ["report:r1"]},
                                  "photo": "photo:e5", "steps": steps,
                                  "hazards": [{"kind": "pinch", "text": "Cup mount", "cites": ["ev:3"]}],
                                  "ppe": [{"text": "Gloves", "cites": ["ev:3"]}]}})])
    d = draft_sop(llm, FACTS, "opl")
    doc = SopDoc.model_validate(d.doc)
    assert doc.key_point == "Change all four cups together" and doc.photo.event_id == "e5"
    assert len(doc.steps) == 5 and check_sop(doc).ready
    assert any("one page" in x.reason for x in d.dropped)


def test_no_provider_no_evidence_and_bad_reply():
    assert draft_sop(None, FACTS, "sop").ai_status == "not_configured"
    empty = SopFacts(title="x", machine_name=None, fault_code=None,
                     facts=(Fact("incident", "incident", "Incident: x"),))
    assert draft_sop(FakeLLM([]), empty, "sop").ai_status == "no_evidence"
    bad = FakeLLM([LLMResponse(text="not json", model="m", usage=Usage(1, 1))] * 2)
    got = draft_sop(bad, FACTS, "sop")
    assert got.ai_status == "failed" and got.doc["steps"] == [] and len(bad.calls) == 2


def test_provider_error_degrades():
    class Boom:
        def complete(self, *a, **k):
            raise RuntimeError("down")

    assert draft_sop(Boom(), FACTS, "opl").ai_status == "failed"
