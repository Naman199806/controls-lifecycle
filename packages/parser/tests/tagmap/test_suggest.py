import json
from pathlib import Path

import pytest

from parser.tagmap import suggest_mappings
from parser.tagmap.score import evaluate

FIX = Path(__file__).parent.parent / "fixtures" / "tagmap"
EXPECTED = json.loads((FIX / "expected.json").read_text())


def run(name, **kw):
    kw.setdefault("name", name)
    return suggest_mappings(FIX / name, **kw)


def best_tags(s):
    return {m.machine: {r: c[0].tag for r, c in m.roles.items()} for m in s.machines}


@pytest.mark.parametrize("name", list(EXPECTED))
def test_known_answers(name):
    got = best_tags(run(name))
    for machine, roles in EXPECTED[name].items():
        assert got[machine] == roles, machine


def test_precision_and_recall_are_perfect_on_synthetic_programs():
    for name, exp in EXPECTED.items():
        r = evaluate(run(name), exp)
        assert r.precision == 1.0 and r.recall == 1.0, (name, r)


def test_every_candidate_shows_evidence_with_a_source():
    for name in EXPECTED:
        for m in run(name).machines:
            for cands in m.roles.values():
                for c in cands:
                    assert c.evidence and c.why()
                    assert all(e.source for e in c.evidence)


def test_rung_evidence_cites_the_rung():
    f = next(m for m in run("packaging_line.L5X").machines if m.machine == "Filler")
    why = f.best("good_count").why()
    assert "Filler/Main rung 1" in why and "ADD(Good_Count,1,Good_Count)" in why
    assert "Filler/Main rung 4" in f.best("fault_code").why() and "21" in f.best("fault_code").why()
    assert "one-shot" in f.best("cycle_complete").why()


def test_commands_setpoints_and_rejects_are_not_picked():
    f = next(m for m in run("packaging_line.L5X").machines if m.machine == "Filler")
    all_tags = {c.tag for cs in f.roles.values() for c in cs}
    assert not all_tags & {"Filler_Run_Cmd", "Reject_Count", "Count_Preset", "Fault_Reset", "Cycle_Timer"}


def test_counter_uses_acc_member_and_bit_array_fault_word():
    cap = next(m for m in run("packaging_line.L5X").machines if m.machine == "Capper")
    assert cap.best("good_count").address == "Program:Capper.Parts_Counter.ACC"
    assert cap.best("fault_code").address == "Program:Capper.Alarm"


def test_udt_members_expand_to_dotted_addresses():
    p = next(m for m in run("packaging_line.L5X").machines if m.machine == "Palletizer_Main")
    assert p.best("run_state").address == "Palletizer.Running"
    assert "RunCmd" not in {c.tag for cs in p.roles.values() for c in cs}


def test_estop_polarity_from_the_name():
    p = next(m for m in run("packaging_line.L5X").machines if m.machine == "Palletizer_Main")
    assert p.best("e_stop").polarity == "true_means_ok"
    f = next(m for m in run("packaging_line.L5X").machines if m.machine == "Filler")
    assert f.best("e_stop").polarity == "true_means_stopped"
    cap = next(m for m in run("packaging_line.L5X").machines if m.machine == "Capper")
    assert cap.best("e_stop").polarity is None and cap.best("e_stop").notes


def test_programs_are_tied_to_installed_base_machines():
    s = run("packaging_line.L5X", machines=[{"id": "m-1", "name": "Filler 2"}, {"id": "m-2", "name": "Capper 1"}])
    ids = {m.machine: m.machine_id for m in s.machines}
    assert ids == {"Capper": "m-2", "Filler": "m-1", "Palletizer_Main": None}


def test_a_tag_is_suggested_for_one_role_only():
    for name in EXPECTED:
        for m in run(name).machines:
            seen = [c.address for cs in m.roles.values() for c in cs]
            assert len(seen) == len(set(seen))


def test_aml_without_tags_warns():
    s = suggest_mappings((FIX.parent / "s7_1500_line4.aml").read_bytes())
    assert not any(m.roles for m in s.machines) and "tag table" in " ".join(s.warnings)


def test_hostile_xml_is_refused():
    bomb = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]><CAEXFile>&b;</CAEXFile>'
    from parser.tagmap.suggest import TagMapError
    with pytest.raises(TagMapError):
        suggest_mappings(bomb)


def test_bad_l5x_raises_typed_error():
    from parser.tagmap.suggest import TagMapError
    with pytest.raises(TagMapError):
        suggest_mappings("<RSLogix5000Content><nope/></RSLogix5000Content>")


def test_no_ai_or_network_imports():
    import parser.tagmap.suggest as s
    src = Path(s.__file__).read_text()
    assert "import ai" not in src and "requests" not in src and "httpx" not in src


def test_abbreviated_names_need_the_logic_to_agree():
    """'Wrp_Cnt' alone is a weak match; the ADD(Wrp_Cnt,1,Wrp_Cnt) rung is what lifts it over the bar."""
    w = run("messy_line.L5X").machines[0]
    why = w.best("good_count").why()
    assert "Wrapper/Main rung 1" in why and w.best("good_count").score >= 5
    assert "Wrp_Cnt_Rej" not in {c.tag for cs in w.roles.values() for c in cs}
    assert "Wrp_Run_Req" not in {c.tag for cs in w.roles.values() for c in cs}


def test_a_weak_name_without_logic_support_is_not_suggested():
    from parser.tagmap import TagRecord, suggest_from_tags
    s = suggest_from_tags([TagRecord("Cnt", "Cnt", "DINT", None, "M", "Cnt"), TagRecord("Run", "Run", "BOOL", None, "M", "Run")])
    assert not any(m.roles for m in s.machines)
