"""Fault-to-logic trace, parser side (brief 92): rung trees, cross-reference, conditions, alias resolution.

Synthetic fixture only (tests/fixtures/trace_capper_faults.L5X). No network, no LLM.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from parser import L5XParseError, analyze_logic
from parser.formats.logic_trace import (
    Branch, Instr, LogicIndex, build_logic_index, conditions_for, parse_rung, parse_st_expr, refs_in,
)

FIX = Path(__file__).parent / "fixtures" / "trace_capper_faults.L5X"


@pytest.fixture(scope="module")
def ix() -> LogicIndex:
    return build_logic_index(FIX)


# ---- rung text -> tree ----------------------------------------------------------------------------

def test_parse_series_and_branch():
    tree, err = parse_rung("XIC(A)[XIC(B),XIO(C)XIC(D)]OTE(E);")
    assert err is None
    assert [type(n).__name__ for n in tree] == ["Instr", "Branch", "Instr"]
    assert tree[0].mnemonic == "XIC" and tree[0].operands == ["A"]
    br = tree[1]
    assert isinstance(br, Branch) and len(br.legs) == 2
    assert [i.mnemonic for i in br.legs[1]] == ["XIO", "XIC"]
    assert tree[2].mnemonic == "OTE"
    ids = [tree[0].id, br.legs[0][0].id, br.legs[1][0].id, br.legs[1][1].id, tree[2].id]
    assert len(set(ids)) == 5                         # every instruction has its own id in the rung


def test_parse_operands_with_index_and_nested_branch():
    tree, err = parse_rung("[XIC(Alarm[3]),[XIC(A),XIC(B)]XIC(C)]MOV(Arr[1,2],Dest);")
    assert err is None
    outer = tree[0]
    assert outer.legs[0][0].operands == ["Alarm[3]"]
    assert isinstance(outer.legs[1][0], Branch)
    assert tree[1].operands == ["Arr[1,2]", "Dest"]  # comma inside [] is not an operand separator


def test_parse_unbalanced_is_reported_not_raised():
    tree, err = parse_rung("XIC(A)[OTE(B);")
    assert err is not None and tree == []


def test_refs_in_operands():
    assert refs_in("Local:1:I.Data.5") == ["Local:1:I.Data.5"]
    assert refs_in("Jam_Tmr.DN") == ["Jam_Tmr.DN"]
    assert refs_in("Speed * 2 + Offset[3]") == ["Speed", "Offset[3]"]
    assert refs_in("S:FS") == ["S:FS"]
    assert refs_in("?") == [] and refs_in("3000") == []


def test_st_expression():
    e = parse_st_expr("Flt_Capper_Jam AND NOT Reset_PB")
    assert e.op == "and" and e.args[1].op == "not" and e.args[1].args[0].ref == "Reset_PB"
    c = parse_st_expr("Air_Pressure < Air_Min")
    assert c.op == "<" and c.args[0].ref == "Air_Pressure"
    assert parse_st_expr("(A OR B) AND C").op == "and"
    assert parse_st_expr("A AND (") is None


# ---- index ---------------------------------------------------------------------------------------

def test_index_reads_tags_comments_and_routines(ix):
    assert ix.controller_name == "Capper_Cell" and ix.has_logic
    jam = ix.tag("Flt_Capper_Jam")
    assert jam.description == "E-104 Capper jam" and jam.data_type == "BOOL"
    assert ix.tag("Jam_Tmr").preset == 3000
    assert ix.tag("flt_capper_jam") is jam                       # tag names are case-insensitive
    r1 = ix.rung("MainProgram", "Faults", 1)
    assert r1.comment == "E-104 Capper jam" and r1.citation == "MainProgram/Faults rung 1"
    line2 = ix.rung("MainProgram", "Hmi", 2, kind="line")
    assert line2.comment == "E-300" and line2.st_target == "Flt_LowAir"
    assert line2.citation == "MainProgram/Hmi line 2"


def test_public_logic_map_is_unchanged(ix):
    lm = analyze_logic(FIX)
    assert [r.module for r in ix.logic_map.references] == [r.module for r in lm.references]
    assert {r.module for r in lm.references} >= {"DI_Slot1", "DO_Slot2", "AI_Slot3"}


def test_resolve_alias_chain_to_module(ix):
    op = ix.resolve("Cap_Present", "MainProgram")
    assert op.tag == "Cap_Present" and op.alias_chain == ["Cap_Present", "Cap_Eye"]
    assert op.address == "Local:1:I.Data.5"
    assert op.module == "DI_Slot1" and op.catalog_number == "1756-IB16" and op.vendor == "Rockwell Automation"
    assert op.description == "Cap present (alias of photo eye)"


def test_resolve_timer_member_and_literals(ix):
    op = ix.resolve("Jam_Tmr.DN", "MainProgram")
    assert op.tag == "Jam_Tmr" and op.member == ".DN" and op.data_type == "TIMER" and op.preset == 3000
    assert op.member_note == "done bit"
    assert ix.resolve("104", "MainProgram").literal == 104
    sysop = ix.resolve("S:FS", "MainProgram")
    assert sysop.system and sysop.tag is None
    direct = ix.resolve("Local:1:I.Data.2", "MainProgram")
    assert direct.module == "DI_Slot1" and direct.address == "Local:1:I.Data.2"


# ---- cross-reference -----------------------------------------------------------------------------

def _roles(accesses):
    return sorted((a.rung.citation, a.role, a.instruction or "ST") for a in accesses)


def test_cross_reference_of_a_latched_fault(ix):
    xs = ix.cross_reference("Flt_Capper_Jam")
    assert ("MainProgram/Faults rung 1", "sets", "OTL") in _roles(xs)
    assert ("MainProgram/Faults rung 2", "resets", "OTU") in _roles(xs)
    reads = {a.rung.citation for a in xs if a.role == "reads"}
    assert reads == {"MainProgram/Faults rung 4", "MainProgram/Faults rung 5", "MainProgram/Faults rung 9",
                     "MainProgram/Hmi line 1"}


def test_cross_reference_array_bit_and_whole_word(ix):
    xs = ix.cross_reference("Alarm[12]")
    assert _roles(xs) == [("MainProgram/Faults rung 5", "sets", "OTE")]
    assert xs[0].match == "exact"
    word = ix.cross_reference("Alarm_Word")
    assert _roles(word) == [("MainProgram/Faults rung 8", "resets", "CLR"),
                            ("MainProgram/Faults rung 9", "writes", "MOV")]


def test_cross_reference_member_and_alias_address(ix):
    tmr = ix.cross_reference("Jam_Tmr")
    assert ("MainProgram/Faults rung 0", "writes", "TON") in _roles(tmr)
    assert any(a.role == "reads" and a.match == "member" and a.operand == "Jam_Tmr.DN" for a in tmr)
    eye = ix.cross_reference("Cap_Eye")                       # used only through the Cap_Present alias
    assert [(a.rung.citation, a.match) for a in eye] == [("MainProgram/Faults rung 0", "address")]


def test_cross_reference_st_assignments(ix):
    xs = ix.cross_reference("Flt_LowAir")
    roles = _roles(xs)
    assert ("MainProgram/Hmi line 2", "sets", "ST") in roles
    assert ("MainProgram/Hmi line 4", "resets", "ST") in roles
    line4 = next(a for a in xs if a.rung.number == 4)
    assert line4.rung.st_in_block and not xs[0].rung.st_in_block


def test_conditions_for_setter(ix):
    r1 = ix.rung("MainProgram", "Faults", 1)
    target = next(a for a in ix.cross_reference("Flt_Capper_Jam") if a.role == "sets")
    conds = conditions_for(r1, target.instr_id)
    assert [(c.mnemonic, c.kind, c.operands) for c in conds] == [
        ("XIC", "timer_bit", ["Jam_Tmr.DN"]), ("ONS", "one_shot", ["Jam_ONS"])]
    r0 = ix.rung("MainProgram", "Faults", 0)
    ton = next(i for i in r0.instructions() if i.mnemonic == "TON")
    assert [(c.mnemonic, c.negated) for c in conditions_for(r0, ton.id)] == [("XIC", False), ("XIO", True)]


def test_conditions_only_from_paths_that_feed_the_output():
    tree, _ = parse_rung("XIC(A)[XIC(B)OTE(X),XIC(C)OTE(Y)];")
    from parser.formats.logic_trace import RungInfo
    r = RungInfo(program="P", routine="R", kind="rung", number=0, text="", comment=None, tree=tree)
    y = next(i for i in r.instructions() if i.operands == ["Y"])
    assert [c.operands[0] for c in conditions_for(r, y.id)] == ["A", "C"]
    tree2, _ = parse_rung("[XIC(A),XIC(B)]GRT(S,5)OTE(Z);")
    r2 = RungInfo(program="P", routine="R", kind="rung", number=1, text="", comment=None, tree=tree2)
    z = next(i for i in r2.instructions() if i.mnemonic == "OTE")
    assert [(c.mnemonic, c.kind) for c in conditions_for(r2, z.id)] == [
        ("XIC", "contact"), ("XIC", "contact"), ("GRT", "compare")]


# ---- formats without logic, hostile input ------------------------------------------------------

NO_LOGIC = """<?xml version="1.0"?>
<RSLogix5000Content SchemaRevision="1.0" TargetType="Controller">
  <Controller Name="Bare" ProcessorType="1769-L33ER">
    <Modules><Module Name="Local" CatalogNumber="1769-L33ER" ParentModule="Local"/></Modules>
  </Controller>
</RSLogix5000Content>"""


def test_l5x_without_programs_has_no_logic():
    ix = build_logic_index(NO_LOGIC)
    assert not ix.has_logic and ix.cross_reference("Anything") == []


def test_entity_expansion_is_refused():
    bomb = ('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]>'
            '<RSLogix5000Content><Controller Name="X">&b;</Controller></RSLogix5000Content>')
    with pytest.raises(L5XParseError):
        build_logic_index(bomb)
