"""ai.features.chat_answer (brief 117): a tech's chat message -> machine + fault code -> a short cited reply.

FakeLLM only. The reply is built from the troubleshoot answer's cited items; nothing uncited and nothing that
says a part is compatible or safe to install reaches the channel.
"""
from __future__ import annotations

import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.chat_answer import (
    MachineOption, compose_reply, find_fault_code, pick_machine, reply_markdown, strip_mentions, understand,
)

LINE = [MachineOption("m3", "Robot 3"), MachineOption("m4", "Robot 4"), MachineOption("m5", "Leak tester"),
        MachineOption("m6", "Robot 4 gripper")]


def _answer(**over):
    a = {
        "fault_code": "F214", "question": "F214 on robot 4", "refused": False, "refusal": None,
        "causes": [{"text": "Encoder cable loose at the J2 motor", "sources": ["fault:1"], "likelihood": "high"}],
        "checks": [{"text": "Check the encoder connector at J2 for bent pins", "sources": ["manual:d1:p12"]}],
        "fix_steps": [{"text": "Reseat the J2 encoder connector and clear the fault from the pendant",
                       "sources": ["manual:d1:p12", "fault:1"]}],
        "parts": [{"catalog_number": "A860-2020-T301", "description": "Pulse coder", "manufacturer": "FANUC",
                   "lifecycle_status": "active", "lifecycle_source_url": None, "qty_on_shelf": 2,
                   "bins": ["B-14"], "why": "named in R-2000iC manual p.12", "source": "part:A860-2020-T301"}],
        "last_time": [{"work_order": "WO-1182", "opened_at": "2026-10-02T06:00:00", "closed_at": None,
                       "description": "F214 J2 encoder cable replaced", "failure_code": "F214",
                       "downtime_minutes": 45, "source": "wo:WO-1182"}],
        "safety": [{"key": "loto", "text": "Lock out and tag out the robot before you open the J2 cover.",
                    "source": "rule:loto"}],
        "citations": [
            {"id": "fault:1", "kind": "fault_code", "label": "Fault table F214", "document_id": None, "page": None,
             "quote": None},
            {"id": "manual:d1:p12", "kind": "manual", "label": "R-2000iC manual p.12", "document_id": "d1",
             "page": 12, "quote": "Reseat connector"},
            {"id": "wo:WO-1182", "kind": "work_order", "label": "Work order WO-1182", "document_id": None,
             "page": None, "quote": None},
            {"id": "part:A860-2020-T301", "kind": "part", "label": "Part A860-2020-T301", "document_id": None,
             "page": None, "quote": None},
        ],
        "not_covered": None, "ai_status": "used",
    }
    a.update(over)
    return a


# ---- understanding the message (rules first) -----------------------------------------------------

def test_mentions_are_stripped():
    assert strip_mentions("<@U04BOT> F214 on robot 4") == "F214 on robot 4"
    assert strip_mentions("<at>Racklore</at> F214 on robot 4") == "F214 on robot 4"
    assert strip_mentions("  hi   there ") == "hi there"


def test_fault_code_found():
    assert find_fault_code("F214 on robot 4") == "F214"
    assert find_fault_code("robot 4 throwing SRVO-062 again") == "SRVO-062"
    assert find_fault_code("fault 214 on the leak tester") == "214"
    assert find_fault_code("alarm E-101") == "E-101"
    assert find_fault_code("what is wrong with robot 4") is None
    assert find_fault_code("robot 4 down") is None              # the machine's number is no fault code


def test_machine_picked_by_name():
    m, cands = pick_machine("F214 on robot 4", LINE)
    assert m is not None and m.id == "m4"                       # "Robot 4", not "Robot 4 gripper"
    m, _ = pick_machine("F12 on the robot 4 gripper", LINE)
    assert m.id == "m6"
    m, _ = pick_machine("leak tester shows E-101", LINE)
    assert m.id == "m5"
    m, _ = pick_machine("F214 on R4", LINE)
    assert m.id == "m4"
    m, cands = pick_machine("F214 on the robot", LINE)
    assert m is None and {c.id for c in cands} == {"m3", "m4", "m6"}
    m, cands = pick_machine("F214", LINE)
    assert m is None and cands == []
    only = [MachineOption("x", "Press 1")]
    m, _ = pick_machine("F214", only)                           # a one-machine line: that machine
    assert m.id == "x"


def test_understand_by_rule_makes_no_model_call():
    llm = FakeLLM([])
    ask = understand(llm, "<@U1> F214 on robot 4", LINE)
    assert (ask.status, ask.machine_id, ask.fault_code, ask.via) == ("ok", "m4", "F214", "rule")
    assert llm.calls == []


def test_understand_asks_the_model_only_when_rules_find_no_machine_and_checks_its_pick():
    llm = FakeLLM([LLMResponse(text=json.dumps({"machine_id": "m4", "fault_code": "SRVO-062"}),
                               usage=Usage(10, 5), model="fake")])
    ask = understand(llm, "the fourth robot is throwing SRVO-062", LINE)
    assert (ask.status, ask.machine_id, ask.fault_code, ask.via) == ("ok", "m4", "SRVO-062", "ai")
    assert "Robot 4" in llm.calls[0]["messages"][0].text
    # a machine that is not on the line, or a code the tech never typed, is ignored
    bad = FakeLLM([LLMResponse(text=json.dumps({"machine_id": "m99", "fault_code": "X1"}))])
    ask = understand(bad, "the fourth robot stopped", LINE)
    assert ask.status == "ambiguous" and ask.machine_id is None and ask.fault_code is None
    off_list = FakeLLM([LLMResponse(text=json.dumps({"machine_id": "m5", "fault_code": None}))])
    assert understand(off_list, "the fourth robot stopped", LINE).status == "ambiguous"   # not a robot
    garbled = FakeLLM([LLMResponse(text="not json")])
    assert understand(garbled, "the fourth line machine stopped", LINE).status == "no_machine"


def test_understand_without_model_lists_candidates():
    ask = understand(None, "F214 on the robot", LINE)
    assert ask.status == "ambiguous" and {c.name for c in ask.candidates} == {"Robot 3", "Robot 4", "Robot 4 gripper"}


def test_model_failure_degrades_to_rules():
    class Boom:
        def complete(self, *a, **k):
            raise RuntimeError("provider down")
    assert understand(Boom(), "the fourth robot stopped", LINE).status == "ambiguous"
    assert understand(Boom(), "it stopped again", LINE).status == "no_machine"


# ---- the reply ------------------------------------------------------------------------------------

def test_reply_cites_every_line():
    r = compose_reply(_answer(), machine_name="Robot 4", link="https://app.racklore.test/machines/m4?fault=F214")
    assert r.status == "answered"
    assert r.fix and all(line.refs for line in r.fix)
    labels = [c.label for c in r.citations]
    assert "R-2000iC manual p.12" in labels and "Fault table F214" in labels
    for line in r.fix + r.checks:
        for n in line.refs:
            assert 1 <= n <= len(r.citations)
    assert r.spares[0].startswith("A860-2020-T301: 2 on the shelf (B-14)")
    assert r.last_time and "WO-1182" in r.last_time
    assert r.safety.startswith("Lock out")
    md = reply_markdown(r)
    assert "Robot 4" in md and "F214" in md and "[1]" in md and "https://app.racklore.test/machines/m4" in md


def test_uncited_and_unsafe_lines_never_reach_the_channel():
    a = _answer(fix_steps=[
        {"text": "Swap in the A860-2020-T302, it is compatible and safe to install", "sources": ["manual:d1:p12"]},
        {"text": "Replace the cable", "sources": []},
        {"text": "Use the cited fix", "sources": ["made:up"]},
        {"text": "Reseat the J2 encoder connector", "sources": ["manual:d1:p12"]},
    ])
    r = compose_reply(a, machine_name="Robot 4", link=None)
    texts = " ".join(x.text for x in r.fix).lower()
    assert "compatible" not in texts and "safe to install" not in texts
    assert [x.text for x in r.fix] == ["Reseat the J2 encoder connector"]
    md = reply_markdown(r).lower()
    assert "compatible" not in md and "safe to install" not in md and "drop-in" not in md


def test_spare_status_never_says_compatible():
    a = _answer(parts=[{"catalog_number": "X-1", "description": None, "manufacturer": None,
                        "lifecycle_status": "discontinued", "lifecycle_source_url": None, "qty_on_shelf": 0,
                        "bins": [], "why": "named in fault table", "source": "fault:1"}])
    r = compose_reply(a, machine_name="Robot 4", link=None)
    assert r.spares == ["X-1: none on the shelf · Discontinued"]


def test_refused_and_not_covered():
    r = compose_reply(_answer(refused=True, refusal="I can't help bypass a safety circuit."), machine_name="Robot 4",
                      link=None)
    assert r.status == "refused" and "bypass" in reply_markdown(r)
    empty = _answer(causes=[], checks=[], fix_steps=[], parts=[], last_time=[], citations=[],
                    not_covered="The manuals on file do not cover this.")
    r = compose_reply(empty, machine_name="Robot 4", link="https://x.test/m")
    assert r.status == "not_covered" and "do not cover" in reply_markdown(r)


def test_reply_is_bounded():
    many = _answer(fix_steps=[{"text": "step " * 200, "sources": ["fault:1"]}] * 20)
    r = compose_reply(many, machine_name="Robot 4", link=None)
    assert len(r.fix) <= 3 and all(len(x.text) <= 300 for x in r.fix)
    assert len(reply_markdown(r)) < 3500
