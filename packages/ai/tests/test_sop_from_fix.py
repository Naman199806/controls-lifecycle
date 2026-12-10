"""ai.features.sop_from_fix (brief 158): the candidate rule and the cited draft. FakeLLM only, synthetic fixes."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from rules.sop import SopDoc, check_sop

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.sop_from_fix import (
    MIN_FIXES, RULE_ID, WINDOW_DAYS, Fix, LotoProcedure, ManualPage, candidate_for, draft_from_fixes, fault_key,
    find_candidates,
)

NOW = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
M1, M2 = "m-palletizer", "m-wrapper"


def fix(n, *, machine=M1, code="E-101", days=10, parts=("VC-40",), summary=None, minutes=40, notes=None,
        manual=(), source="incident"):
    return Fix(id=f"{'inc' if source == 'incident' else 'wo'}:{n}", source=source, machine_id=machine,
               fault_code=code, fixed_at=NOW - timedelta(days=days), title=f"Palletizer drops cartons #{n}",
               notes=tuple(notes or (f"Changed the vacuum cups, run {n}",)), parts=tuple(parts), minutes=minutes,
               summary=summary, manual_pages=tuple(manual))


def reply(obj):
    return LLMResponse(text=json.dumps(obj), model="fake-model-1", usage=Usage(700, 250))


# ---- the candidate rule ---------------------------------------------------------------------------

def test_three_same_part_fixes_in_six_months_make_a_candidate():
    got = find_candidates([fix(1, days=5), fix(2, days=60), fix(3, days=170, parts=("vc 40",))], existing_sops=[],
                          now=NOW)
    assert len(got) == 1
    c = got[0]
    assert (c.machine_id, c.fault_key, c.way, c.way_value, c.count) == (M1, "E101", "part", "VC-40", 3)
    assert [f.id for f in c.fixes] == ["inc:1", "inc:2", "inc:3"]          # newest first
    assert c.median_minutes == 40 and c.rule_id == RULE_ID
    assert "3 times" in c.reason and "no SOP" in c.reason


def test_two_fixes_are_not_enough():
    assert MIN_FIXES == 3
    assert find_candidates([fix(1), fix(2)], existing_sops=[], now=NOW) == []


def test_fixes_older_than_six_months_do_not_count():
    assert WINDOW_DAYS == 183
    old = [fix(1, days=10), fix(2, days=100), fix(3, days=200)]
    assert find_candidates(old, existing_sops=[], now=NOW) == []
    assert find_candidates([*old, fix(4, days=183)], existing_sops=[], now=NOW)[0].count == 3


def test_different_ways_machines_or_faults_do_not_add_up():
    mixed = [fix(1, parts=("VC-40",)), fix(2, parts=("SNS-9",)), fix(3, parts=("VLV-2",)),     # three different parts
             fix(4, machine=M2), fix(5, machine=M2, code="E-202"), fix(6, code=None)]           # other machine / fault
    assert find_candidates(mixed, existing_sops=[], now=NOW) == []


def test_fault_codes_match_in_any_spelling():
    assert fault_key("E-0101") == fault_key("e 101") == fault_key("E101") == "E101"
    got = find_candidates([fix(1, code="E-101", days=1), fix(2, code="e101", days=2), fix(3, code="E 0101", days=3)], existing_sops=[], now=NOW)
    assert got[0].count == 3 and got[0].fault_code == "E-101"


def test_same_confirmed_summary_counts_as_the_same_way():
    s = "Replaced the worn vacuum cups and checked 0.6 bar."
    got = find_candidates([fix(1, parts=(), summary=s), fix(2, parts=(), summary=s.upper()),
                           fix(3, parts=(), summary=s.rstrip("."))], existing_sops=[], now=NOW)
    assert got[0].way == "summary" and got[0].count == 3


def test_an_existing_sop_for_that_machine_and_fault_blocks_the_candidate():
    fs = [fix(1), fix(2), fix(3)]
    assert find_candidates(fs, existing_sops=[(M1, "E101")], now=NOW) == []
    assert find_candidates(fs, existing_sops=[(M2, "E-101"), (M1, "E-202"), (M1, None)], now=NOW)[0].count == 3


def test_the_most_repeated_way_wins_and_only_its_fixes_are_cited():
    fs = [fix(1, parts=("VC-40", "SNS-9")), fix(2, parts=("VC-40",)), fix(3, parts=("VC-40",)),
          fix(4, parts=("VC-40", "SNS-9")), fix(5, parts=("SNS-9",)), fix(6, parts=("HOSE-1",))]
    c = find_candidates(fs, existing_sops=[], now=NOW)[0]
    assert c.way_value == "VC-40" and c.count == 4
    assert {f.id for f in c.fixes} == {"inc:1", "inc:2", "inc:3", "inc:4"}
    assert candidate_for(fs, machine_id=M1, fault_code="e-101", existing_sops=[], now=NOW) == c
    assert candidate_for(fs, machine_id=M2, fault_code="E-101", existing_sops=[], now=NOW) is None


def test_work_orders_count_as_fixes():
    got = find_candidates([fix(1), fix(2, source="work_order"), fix(3, source="work_order")], existing_sops=[], now=NOW)
    assert got[0].count == 3 and {f.source for f in got[0].fixes} == {"incident", "work_order"}


# ---- the draft ------------------------------------------------------------------------------------

LOTO = LotoProcedure(id="tpl-1", href="/machines/m-palletizer/loto",
                     sources=(("Main disconnect", "MCC-4 bucket 2"), ("Air supply", "Valve V-12")))


def candidate(manual=()):
    fs = [fix(1, days=5, manual=manual, minutes=30), fix(2, days=50, minutes=45, parts=("VC-40", "SNS-9")),
          fix(3, days=90, minutes=40, manual=manual)]
    return find_candidates(fs, existing_sops=[], now=NOW)[0]


def good_reply():
    return reply({"sop": {
        "title": {"text": "Change the palletizer vacuum cups", "cites": ["inc:1"]},
        "tools": [{"text": "Cup removal tool", "cites": ["inc:2"]}, {"text": "Torque wrench", "cites": []}],
        "steps": [
            {"kind": "isolate", "text": "Lock out the cell", "cites": ["inc:1"]},
            {"kind": "hands_on", "text": "Fit four new VC-40 cups", "cites": ["inc:1", "inc:2", "inc:99"]},
            {"kind": "hands_on", "text": "Recalibrate the vision system", "cites": []},               # no fix: out
            {"kind": "hands_on", "text": "Bypass the light curtain to test", "cites": ["inc:3"]},     # unsafe: out
            {"kind": "hands_on", "text": "VC-40 is a drop-in replacement for VC-38", "cites": ["inc:3"]},  # compat
            {"kind": "dance", "text": "Wiggle it", "cites": ["inc:3"]},                              # unknown kind
            {"kind": "verify", "text": "Vacuum reads 0.6 bar", "cites": ["inc:3"]}],
        "cautions": [{"text": "Bleed the air before touching the gripper", "cites": ["inc:2"]}]}})


def test_loto_is_step_one_and_every_other_step_cites_a_fix():
    llm = FakeLLM([good_reply()])
    d = draft_from_fixes(llm, candidate(), machine_name="Palletizing robot", loto=LOTO)
    steps = d.doc["steps"]
    assert steps[0]["kind"] == "isolate" and steps[0]["cites"] == ["loto:tpl-1"]
    assert "MCC-4 bucket 2" in steps[0]["text"] and LOTO.href in steps[0]["caution"]
    assert d.items["steps[0]"]["origin"] == "record"
    fix_ids = {"inc:1", "inc:2", "inc:3"}
    for i, s in enumerate(steps[1:], start=1):
        assert s["cites"] and set(s["cites"]) <= fix_ids, s
        assert d.items[f"steps[{i}]"] == {"origin": "ai", "cites": s["cites"]}
    assert [s["text"] for s in steps[1:]] == ["Fit four new VC-40 cups", "Vacuum reads 0.6 bar"]
    assert steps[1]["cites"] == ["inc:1", "inc:2"]                         # the unknown id is not kept
    assert [s["id"] for s in steps] == ["s1", "s2", "s3"]
    reasons = {x.path: x.reason for x in d.dropped}
    assert "LOTO procedure is step 1" in reasons["steps[0]"]
    assert "no fix supports" in reasons["steps[2]"]
    assert "safety" in reasons["steps[3]"] and "compatible" in reasons["steps[4]"]
    assert "not a step kind" in reasons["steps[5]"]
    assert d.doc["tools"] == ["Cup removal tool"] and d.doc["cautions"] == ["Bleed the air before touching the gripper"]
    assert d.title == "Change the palletizer vacuum cups" and d.ai_status == "ok" and d.message is None
    SopDoc.model_validate(d.doc)                                           # the brief 95 document shape


def test_the_model_sees_only_the_candidates_fixes():
    llm = FakeLLM([good_reply()])
    draft_from_fixes(llm, candidate(), machine_name="Palletizing robot", loto=LOTO)
    prompt = llm.calls[0]["messages"][0].text
    assert "[inc:1]" in prompt and "[inc:3]" in prompt and "took 45 min" in prompt and "parts: VC-40, SNS-9" in prompt
    assert "never invent" in llm.calls[0]["system"]


def test_without_a_loto_procedure_the_draft_says_so_and_the_rules_block_approval():
    d = draft_from_fixes(FakeLLM([good_reply()]), candidate(), machine_name="Palletizing robot", loto=None)
    assert d.doc["steps"][0]["kind"] == "isolate" and d.doc["steps"][0]["cites"] == ["inc:1"]   # the fix showed it
    assert "No LOTO procedure" in (d.message or "")
    res = check_sop(SopDoc.model_validate(d.doc))
    assert not res.ready                                                  # hazards / PPE still missing: a person adds


def test_parts_and_manual_pages_come_from_the_cited_fixes():
    page = ManualPage(document_id="doc-1", page=42, filename="palletizer-manual.pdf", code="E-101")
    d = draft_from_fixes(None, candidate(manual=(page,)), machine_name="Palletizing robot", loto=LOTO)
    assert [p["catalog"] for p in d.doc["parts"]] == ["VC-40", "SNS-9"]
    assert d.doc["parts"][0]["cites"] == ["inc:1", "inc:2", "inc:3"]      # newest first and d.doc["parts"][1]["cites"] == ["inc:2"]
    assert d.manual_pages == [{"document_id": "doc-1", "filename": "palletizer-manual.pdf", "page": 42,
                               "code": "E-101", "cites": ["inc:1", "inc:3"]}]
    assert d.proven["fix_count"] == 3 and d.proven["median_minutes"] == 40 and d.proven["rule_id"] == RULE_ID
    assert d.proven["loto"] == {"id": "tpl-1", "href": LOTO.href}


def test_no_provider_keeps_the_record_frame_and_writes_no_steps():
    d = draft_from_fixes(None, candidate(), machine_name="Palletizing robot", loto=LOTO)
    assert d.ai_status == "not_configured" and [s["kind"] for s in d.doc["steps"]] == ["isolate"]
    assert d.calls == 0 and "by hand" in (d.message or "")


def test_a_bad_reply_is_retried_once_then_degrades():
    llm = FakeLLM([LLMResponse(text="not json", model="m", usage=Usage(1, 1)),
                   LLMResponse(text="{}", model="m", usage=Usage(1, 1))])
    d = draft_from_fixes(llm, candidate(), loto=None)
    assert d.ai_status == "failed" and d.calls == 2 and d.doc["steps"] == []
    meta = d.meta()
    assert meta["source"] == "sop_from_fix" and meta["ai_status"] == "failed"


def test_a_provider_error_degrades_never_raises():
    class Boom:
        def complete(self, *a, **k):
            raise RuntimeError("provider down")
    d = draft_from_fixes(Boom(), candidate(), loto=LOTO)
    assert d.ai_status == "failed" and [s["kind"] for s in d.doc["steps"]] == ["isolate"]
