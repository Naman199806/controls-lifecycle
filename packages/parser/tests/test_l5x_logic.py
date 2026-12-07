from pathlib import Path

import pytest

from parser.formats.rockwell_l5x import L5XParseError
from parser.formats.rockwell_logic import analyze_logic

FIX = Path(__file__).parent / "fixtures" / "logic_filler.L5X"


@pytest.fixture(scope="module")
def lm():
    return analyze_logic(FIX)


def places(refs):
    return sorted((r.routine, r.number) for r in refs)


def test_structure(lm):
    assert [p.name for p in lm.programs] == ["MainProgram", "SpareProgram"]
    routines = {(r.program, r.name): r.type for r in lm.routines}
    assert routines == {("MainProgram", "MainRoutine"): "RLL", ("MainProgram", "Pack_ST"): "ST",
                        ("SpareProgram", "Idle"): "FBD"}
    assert lm.tasks[0].name == "MainTask" and lm.tasks[0].programs == ["MainProgram"]
    assert lm.tasks[0].type == "CONTINUOUS"


def test_tags_and_aois(lm):
    by = {(t.scope, t.name): t for t in lm.tags}
    assert by[("controller", "VFD_Ready")].alias_for == "Filler_VFD:I.Ready"
    assert by[("MainProgram", "Run_Cmd")].alias_for == "Filler_VFD:O.RunCmd"
    assert by[("MainProgram", "Counter1")].data_type == "DINT"
    assert lm.aois_defined == ["Motor_Ctl", "Unused_AOI"]
    assert lm.aois_used == ["Motor_Ctl"]


def test_dependents_di_slot2(lm):
    refs = lm.dependents_of("DI_Slot2")
    assert places(refs) == [("MainRoutine", 0), ("Pack_ST", 1)]
    st = next(r for r in refs if r.routine == "Pack_ST")
    assert st.via_alias == "Pkg_Done" and st.program == "MainProgram"
    assert st.kind == "line" and st.direction == "I"


def test_dependents_do_slot3(lm):
    refs = lm.dependents_of("DO_Slot3")
    assert places(refs) == [("MainRoutine", 0), ("MainRoutine", 2), ("Pack_ST", 2)]
    assert any(r.instruction == "SSV" for r in refs)


def test_alias_chain_resolution(lm):
    refs = lm.dependents_of("Filler_VFD")
    assert places(refs) == [("MainRoutine", 1), ("MainRoutine", 1), ("Pack_ST", 1)]
    chain = next(r for r in refs if r.text == "VFD_Alias2")
    assert chain.via_alias == "VFD_Alias2" and chain.resolved == "Filler_VFD:I.Ready"
    prog_alias = next(r for r in refs if r.text == "Run_Cmd")
    assert prog_alias.direction == "O"


def test_name_lookup_case_insensitive(lm):
    assert lm.dependents_of("di_slot2") == lm.dependents_of("DI_Slot2")
    assert lm.dependents_of("NoSuchModule") == []


def test_gsv_ssv_module_objects(lm):
    kinds = {(a.instruction, a.module, a.attribute) for a in lm.object_accesses}
    assert kinds == {("GSV", "AI_Slot4", "EntryStatus"), ("SSV", "DO_Slot3", "Mode")}
    assert [r.routine for r in lm.dependents_of("AI_Slot4")] == ["MainRoutine"]


def test_unused_modules(lm):
    assert lm.modules_without_references() == ["Spare_Slot5"]


def test_comment_not_counted(lm):
    assert lm.dependents_of("Spare_Slot5") == []


def test_msg_comm_path(lm):
    assert len(lm.messages) == 1
    m = lm.messages[0]
    assert (m.routine, m.number, m.tag) == ("MainRoutine", 2, "Plant_Msg")
    assert m.path == "1,192.168.1.50" and m.target_module == "Filler_VFD"


def test_produced_consumed(lm):
    pc = {(t.name, t.kind, t.producer, t.remote_tag) for t in lm.produced_consumed}
    assert pc == {("Line_Status", "produced", None, None),
                  ("Upstream_Run", "consumed", "Upstream_PLC", "Line_Run")}


def test_accepts_string_and_bytes():
    raw = FIX.read_bytes()
    assert analyze_logic(raw).dependents_of("DI_Slot2")
    assert analyze_logic(raw.decode("utf-8")).dependents_of("DI_Slot2")


def test_rejects_non_l5x():
    with pytest.raises(L5XParseError):
        analyze_logic("<Project><Item/></Project>")
    with pytest.raises(L5XParseError):
        analyze_logic("<unclosed")


def test_blocks_entity_expansion():
    evil = (
        '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
        '<RSLogix5000Content><Controller Name="&b;"/></RSLogix5000Content>'
    )
    with pytest.raises(Exception):
        analyze_logic(evil)


def test_alias_cycle_does_not_hang():
    xml = ('<RSLogix5000Content><Controller Name="C"><Tags>'
           '<Tag Name="A" TagType="Alias" AliasFor="B"/><Tag Name="B" TagType="Alias" AliasFor="A"/>'
           '</Tags><Programs><Program Name="P"><Routines><Routine Name="R" Type="RLL"><RLLContent>'
           '<Rung Number="0"><Text>XIC(A);</Text></Rung></RLLContent></Routine></Routines></Program>'
           '</Programs></Controller></RSLogix5000Content>')
    assert analyze_logic(xml).references == []
