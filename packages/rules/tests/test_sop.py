"""rules.sop (brief 95): SOP / one-point lesson structure checks and the skills matrix. Synthetic data only."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from rules import sop as r

T = datetime(2026, 12, 1, tzinfo=timezone.utc)


def step(i, kind, text="Do the thing", **kw):
    return {"id": f"s{i}", "kind": kind, "text": text, **kw}


def good_sop(**over):
    d = {
        "kind": "sop",
        "hazards": [{"kind": "electrical", "text": "480 V in the gripper valve panel"}],
        "ppe": ["Safety glasses", "Cut-resistant gloves"],
        "tools": ["4 mm hex key"],
        "parts": [{"catalog": "VC-40", "description": "Vacuum cup set", "qty": 1}],
        "steps": [step(1, "prepare", "Stop the cell at the end of the cycle"),
                  step(2, "isolate", "Lock out the main disconnect and the air dump valve; try-start to verify zero energy"),
                  step(3, "hands_on", "Replace the four vacuum cups", photo={"incident_id": "i1", "event_id": "e1"}),
                  step(4, "restore", "Remove your lock and restore air"),
                  step(5, "verify", "Vacuum reads at least 0.6 bar on the HMI")],
        "cautions": ["The arm can drop when air is removed: support it first"],
    }
    d.update(over)
    return r.SopDoc.model_validate(d)


def codes(res, blocking=True):
    return {i.code for i in res.issues if i.blocking == blocking}


def test_complete_sop_is_ready_with_sources():
    res = r.check_sop(good_sop())
    assert res.ready and codes(res) == set() and codes(res, False) == set()
    assert res.policy_version == r.POLICY_VERSION and "1910.147" in res.source and "ISO 14119" in res.source


def test_no_hazards_ppe_tools_or_verification_blocks():
    res = r.check_sop(good_sop(hazards=[], ppe=[], tools=[], steps=[
        step(1, "isolate", "Lock out"), step(2, "hands_on", "Replace cups")]))
    assert not res.ready
    assert codes(res) == {"no_hazards", "no_ppe", "no_tools", "no_verification"}
    assert codes(res, False) == {"no_restore"}


def test_hands_on_before_loto_blocks_and_names_the_step():
    res = r.check_sop(good_sop(steps=[step(1, "hands_on", "Replace cups"), step(2, "isolate", "Lock out"),
                                      step(3, "verify", "Vacuum ok")]))
    assert not res.ready
    issue = next(i for i in res.issues if i.code == "hands_on_before_loto")
    assert issue.field == "steps[0]" and "step 1" in issue.message.lower()


def test_no_isolation_at_all_blocks():
    res = r.check_sop(good_sop(steps=[step(1, "hands_on", "Replace cups"), step(2, "verify", "Vacuum ok")]))
    assert "no_loto" in codes(res) and "hands_on_before_loto" not in codes(res)


def test_verification_must_come_after_the_work():
    res = r.check_sop(good_sop(steps=[step(1, "verify", "Vacuum ok"), step(2, "isolate", "Lock out"),
                                      step(3, "hands_on", "Replace cups")]))
    assert "verification_before_work" in codes(res)


@pytest.mark.parametrize("text", [
    "Bypass the light curtain to jog the arm", "Jumper the door interlock while testing",
    "Defeat the guard switch", "Mute the safety scanner", "Disable the e-stop circuit",
    "Override the interlock and run in auto", "Tape the guard switch closed",
])
def test_any_text_that_bypasses_a_guard_or_interlock_blocks(text):
    res = r.check_sop(good_sop(cautions=[text]))
    assert "bypasses_safety" in codes(res)
    assert r.bypasses_safety(text)


def test_writing_to_a_controller_blocks():
    res = r.check_sop(good_sop(steps=good_sop().model_dump()["steps"] + [
        step(9, "verify", "Download the fixed program to the PLC")]))
    assert "writes_controller" in codes(res)


def test_plain_safety_words_are_fine():
    for t in ("Check the interlock works before restart", "Verify the guard is closed", "Test the e-stop"):
        assert not r.bypasses_safety(t), t


def test_duplicate_step_ids_and_empty_steps():
    res = r.check_sop(good_sop(steps=[step(1, "isolate"), step(1, "verify")]))
    assert "duplicate_step_id" in codes(res)
    assert "no_steps" in codes(r.check_sop(good_sop(steps=[])))


def test_opl_rules():
    opl = r.SopDoc.model_validate({
        "kind": "opl", "hazards": [{"kind": "pinch", "text": "Pinch point at the cup mount"}], "ppe": ["Gloves"],
        "key_point": "Cups are worn when the lip is cracked: change all four together",
        "photo": {"incident_id": "i1", "event_id": "e9"}})
    res = r.check_sop(opl)
    assert res.ready, res.issues
    empty = opl.model_copy(update={"key_point": " "})
    assert "no_key_point" in codes(r.check_sop(empty))
    long_ = opl.model_copy(update={"steps": [r.Step(id=f"s{i}", kind="inspect", text="Look") for i in range(6)]})
    assert "opl_too_long" in codes(r.check_sop(long_))
    hands = opl.model_copy(update={"steps": [r.Step(id="s1", kind="hands_on", text="Swap the cups")]})
    assert {"no_loto", "no_verification"} <= codes(r.check_sop(hands))
    assert "no_hazards" in codes(r.check_sop(opl.model_copy(update={"hazards": []})))


def test_model_limits():
    with pytest.raises(ValidationError):
        r.SopDoc.model_validate({"kind": "sop", "steps": [{"id": "s1", "kind": "jump", "text": "x"}]})
    with pytest.raises(ValidationError):
        r.SopDoc.model_validate({"kind": "sop", "parts": [{"catalog": "X", "qty": 0}]})
    with pytest.raises(ValidationError):
        r.SopDoc.model_validate({"kind": "sop", "surprise": 1})


def test_layout_describes_kinds():
    lay = r.layout()
    assert [k["key"] for k in lay["step_kinds"]] == list(r.STEP_KINDS)
    assert lay["levels"][0]["label"] == "Aware" and lay["levels"][4]["label"] == "Can teach"


# ---- skills matrix ----------------------------------------------------------------------------

M1, M2 = "m-pal", "m-wrap"


def machines():
    return [r.MachineRef(id=M1, name="Palletizing robot"), r.MachineRef(id=M2, name="Stretch wrapper")]


def test_derive_skills_from_machines_and_fault_codes():
    got = r.derive_skills(machines(), [r.FaultRef(machine_id=M1, code="e-101", label="Low vacuum"),
                                       r.FaultRef(machine_id=M1, code="E-101 "),            # same code again
                                       r.FaultRef(machine_id="other", code="E-9"),          # not on this line
                                       r.FaultRef(machine_id=M2, code="W-7")])
    assert [s.key for s in got] == [f"machine:{M1}", f"fault:{M1}:E-101", f"machine:{M2}", f"fault:{M2}:W-7"]
    assert got[1].name == "Palletizing robot · fault E-101 (Low vacuum)" and got[1].kind == "fault_code"
    assert got[0].name == "Palletizing robot · run, reset and fix" and got[0].machine_id == M1


def ev(kind, ref, at=T):
    return r.SkillEvidence(kind=kind, ref=ref, label=ref, at=at)


def test_proposed_level_from_evidence_never_auto_promotes():
    assert r.propose_level([]).level == 0
    assert r.propose_level([ev("incident_fixed", "i1")]).level == 2
    assert r.propose_level([ev("sop_signoff", "s1")]).level == 2
    three = [ev("incident_fixed", f"i{i}") for i in range(3)]
    assert r.propose_level(three).level == 2                     # three fixes but no sign-off: 2
    assert r.propose_level(three + [ev("sop_signoff", "s1")]).level == 3
    four = r.propose_level(three + [ev("sop_signoff", "s1"), ev("trained_other", "s2")])
    assert four.level == 4 and four.reasons
    assert r.propose_level([ev("incident_fixed", "i1"), ev("incident_fixed", "i1")]).level == 2   # counted once
    assert r.propose_level([ev("incident_assisted", "i1")]).level == 1


def test_matrix_gaps_per_shift():
    skills = r.derive_skills(machines(), [r.FaultRef(machine_id=M1, code="E-101")])
    people = [r.PersonRef(id="p1", name="Ana", shift="day"), r.PersonRef(id="p2", name="Ben", shift="day"),
              r.PersonRef(id="p3", name="Cy", shift="night")]
    levels = [r.LevelRef(person_id="p1", skill_key=f"machine:{M1}", level=3),
              r.LevelRef(person_id="p2", skill_key=f"machine:{M1}", level=2),
              r.LevelRef(person_id="p3", skill_key=f"machine:{M1}", level=1),
              r.LevelRef(person_id="p1", skill_key=f"fault:{M1}:E-101", level=4),
              r.LevelRef(person_id="p3", skill_key=f"machine:{M2}", level=2)]
    evidence = {("p3", f"machine:{M1}"): [ev("incident_fixed", "i7")]}
    m = r.skills_matrix(skills, people, levels, evidence=evidence)
    assert m.shifts == ["day", "night"]
    cell = m.cell("p3", f"machine:{M1}")
    assert (cell.level, cell.proposed_level) == (1, 2)          # proposed, not applied
    assert m.cell("p2", f"machine:{M2}").level == 0
    gaps = {(g.skill_key, g.shift): g.severity for g in m.gaps}
    assert gaps[(f"machine:{M1}", "night")] == "nobody"          # nobody on nights can fix the palletizer
    assert (f"machine:{M1}", "day") not in gaps                  # two people on days
    assert gaps[(f"fault:{M1}:E-101", "day")] == "single"        # one person only
    assert gaps[(f"machine:{M2}", "day")] == "nobody"
    assert gaps[(f"machine:{M2}", "night")] == "single"
    msg = next(g for g in m.gaps if g.skill_key == f"machine:{M1}" and g.shift == "night").message
    assert "night" in msg and "Palletizing robot" in msg
    assert m.min_level == r.FIX_LEVEL == 2


def test_matrix_rejects_bad_levels():
    with pytest.raises(ValidationError):
        r.LevelRef(person_id="p", skill_key="k", level=5)
    with pytest.raises(r.SopInputError):
        r.skills_matrix([], [], [], min_level=9)
