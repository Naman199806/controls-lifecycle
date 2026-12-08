"""Fault-to-logic trace, rules side (brief 92): fault code -> tag -> setter rungs -> conditions -> live evaluation.

Synthetic fixture only. Deterministic: no LLM, no network.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from parser.formats.logic_trace import build_logic_index, parse_rung, RungInfo
from rules import fault_trace as ft

FIX = Path(__file__).resolve().parents[2] / "parser" / "tests" / "fixtures" / "trace_capper_faults.L5X"
NOW = datetime(2026, 12, 8, 10, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def ix():
    return build_logic_index(FIX)


def live(**vals):
    """tag=value (fresh) or tag=(value, age_seconds)."""
    out = []
    for k, v in vals.items():
        value, age = v if isinstance(v, tuple) else (v, 2)
        out.append(ft.LiveValue(tag=k.replace("__", "."), value=value, ts=NOW - timedelta(seconds=age)))
    return out


# ---- fault code -> tag --------------------------------------------------------------------------

def test_code_patterns():
    assert ft.normalize_code(" e-104 ") == "e104"
    pat = ft.code_pattern("E-104")
    assert pat.search("alarm E104 jam") and pat.search("E_104") and pat.search("(E-104)")
    assert not pat.search("E-1040") and not pat.search("XE-104x")


def test_code_found_by_description_and_comment(ix):
    ms = ft.find_tags(ix, "E-104")
    assert ms[0].tag == "Flt_Capper_Jam" and ms[0].method == "tag_description"
    assert "rung_comment" in ms[0].also and ms[0].citation is None
    assert ft.choose(ms) == ("Flt_Capper_Jam", False)


def test_alarm_map_wins_and_bit_is_appended(ix):
    amap = [ft.AlarmMapEntry(fault_code="E-104", tag="Alarm_Word", bit=3, text="Capper jam", source="alarms.xml")]
    ms = ft.find_tags(ix, "e104", alarm_map=amap)
    assert ms[0].tag == "Alarm_Word.3" and ms[0].method == "alarm_map" and "alarms.xml" in ms[0].evidence
    assert ft.choose(ms) == ("Alarm_Word.3", False)


def test_ambiguous_matches_are_listed_not_guessed(ix):
    ms = ft.find_tags(ix, "E-200")
    assert {m.tag for m in ms} == {"Flt_Guard", "Flt_Guard_Latched"}
    assert ft.choose(ms) == (None, True)
    t = ft.build_fault_trace(ix, "E-200", now=NOW)
    assert t.status == "ambiguous" and t.tag is None and len(t.matches) == 2 and t.setters == []
    picked = ft.build_fault_trace(ix, "E-200", tag="Flt_Guard_Latched", now=NOW)
    assert picked.status == "ok" and picked.tag == "Flt_Guard_Latched"


def test_st_comment_numeric_index_and_fault_text(ix):
    assert ft.find_tags(ix, "E-300")[0].tag == "Flt_LowAir"
    idx = ft.find_tags(ix, "12")
    assert idx[0].tag == "Alarm[12]" and idx[0].method == "array_index"
    by_text = ft.find_tags(ix, "F77", fault_text="Capper overtorque")
    assert [m.tag for m in by_text] == ["Flt_Overtorque"] and by_text[0].method == "fault_text"
    assert ft.find_tags(ix, "F77") == []


def test_no_match_and_unknown_tag(ix):
    t = ft.build_fault_trace(ix, "Z-999", now=NOW)
    assert t.status == "no_match" and "Z-999" in t.message
    bad = ft.build_fault_trace(ix, "Z-999", tag="Not_A_Tag", now=NOW)
    assert bad.status == "no_match" and "Not_A_Tag" in bad.message


# ---- cross-reference and rung view ----------------------------------------------------------------

def test_trace_setters_resetters_readers(ix):
    t = ft.build_fault_trace(ix, "E-104", now=NOW)
    assert t.status == "ok" and t.tag == "Flt_Capper_Jam"
    assert [(r.citation, r.instruction) for r in t.setters] == [("MainProgram/Faults rung 1", "OTL")]
    assert [(r.citation, r.instruction) for r in t.resetters] == [("MainProgram/Faults rung 2", "OTU")]
    assert {r.citation for r in t.readers} >= {"MainProgram/Faults rung 4", "MainProgram/Hmi line 1"}
    rung1 = t.setters[0]
    assert rung1.comment == "E-104 Capper jam"
    assert [(c.mnemonic, c.kind) for c in rung1.conditions] == [("XIC", "timer_bit"), ("ONS", "one_shot")]
    dn = rung1.conditions[0].operands[0]
    assert dn.preset == 3000 and dn.member_note == "done bit"
    roles = [n.role for n in rung1.tree]
    assert roles == ["condition", "condition", "target"]
    assert t.tag_view.description == "E-104 Capper jam"
    assert ft.INSTRUCTION_SOURCE in t.sources and ft.POLICY_SOURCE in t.sources


def test_upstream_follows_the_timer_to_its_inputs(ix):
    t = ft.build_fault_trace(ix, "E-104", now=NOW)
    up = t.upstream
    assert [(r.citation, r.instruction, r.feeds) for r in up] == [("MainProgram/Faults rung 0", "TON", "Jam_Tmr.DN")]
    ops = [c.operands[0] for c in up[0].conditions]
    assert [(o.tag, o.address, o.module, o.catalog_number) for o in ops] == [
        ("Capper_Running", "Local:1:I.Data.2", "DI_Slot1", "1756-IB16"),
        ("Cap_Present", "Local:1:I.Data.5", "DI_Slot1", "1756-IB16")]
    assert t.parts[0].module == "DI_Slot1" and set(t.parts[0].tags) == {"Capper_Running", "Cap_Present"}
    assert "Jam_Tmr.DN" in t.watch_tags and "Cap_Present" in t.watch_tags and "Flt_Capper_Jam" in t.watch_tags


# ---- live evaluation ------------------------------------------------------------------------------

def test_without_a_collector_nothing_is_evaluated(ix):
    t = ft.build_fault_trace(ix, "E-104", now=NOW)
    assert not t.live.connected and t.fault_active is None
    c = t.upstream[0].conditions[1]
    assert c.passes is None and c.effect == "unknown" and c.operands[0].freshness == "not_live"


def test_live_values_mark_causing_and_blocking(ix):
    vals = live(Flt_Capper_Jam=1, Jam_Tmr__DN=1, Capper_Running=1, Cap_Present=0)
    t = ft.build_fault_trace(ix, "E-104", values=vals, live_connected=True, now=NOW)
    assert t.fault_active is True
    r0 = t.upstream[0]
    assert [(c.operands[0].tag, c.passes, c.effect) for c in r0.conditions] == [
        ("Capper_Running", True, "causing"), ("Cap_Present", True, "causing")]
    assert r0.energized is True
    assert t.setters[0].energized is True                      # DN on: the latch conditions are true
    assert t.parts[0].effect == "causing"
    # the fault clears when the cap is back: XIO(Cap_Present) now blocks the timer
    t2 = ft.build_fault_trace(ix, "E-104", values=live(Capper_Running=1, Cap_Present=1), live_connected=True, now=NOW)
    c = t2.upstream[0].conditions[1]
    assert c.passes is False and c.effect == "blocking" and t2.upstream[0].energized is False


def test_stale_values_are_never_current(ix):
    vals = live(Capper_Running=(1, 31), Cap_Present=(0, 5))
    t = ft.build_fault_trace(ix, "E-104", values=vals, live_connected=True, now=NOW)
    run, cap = t.upstream[0].conditions
    assert run.operands[0].freshness == "stale" and run.operands[0].value == 1
    assert run.passes is None and run.effect == "stale"
    assert cap.operands[0].freshness == "current" and cap.passes is True
    assert t.upstream[0].energized is None                    # unknown AND true = unknown
    missing = t.setters[0].conditions[0]
    assert missing.operands[0].freshness == "missing" and missing.effect == "unknown"
    assert t.live.stale == 1 and t.live.current == 1 and t.live.stale_after_s == 30


def test_compare_and_branch_evaluation(ix):
    t = ft.build_fault_trace(ix, "Capper overtorque", tag="Flt_Overtorque",
                             values=live(Torque_Raw=92.5, Torque_Limit=80), live_connected=True, now=NOW)
    r3 = t.setters[0]
    assert r3.conditions[0].mnemonic == "GRT" and r3.conditions[0].passes is True and r3.energized is True
    assert t.parts[0].module == "AI_Slot3"
    beacon = ft.build_fault_trace(ix, "x", tag="Beacon", values=live(Flt_Capper_Jam=0, Flt_Overtorque=1),
                                  live_connected=True, now=NOW)
    b = beacon.setters[0]
    assert b.energized is True and [c.passes for c in b.conditions] == [False, True]


def test_structured_text_setter(ix):
    t = ft.build_fault_trace(ix, "E-300", values=live(Air_Pressure=4.1, Air_Min=5.0), live_connected=True, now=NOW)
    st = next(r for r in t.setters if r.citation == "MainProgram/Hmi line 2")
    assert st.kind == "line" and st.evaluable and st.energized is True
    assert st.conditions[0].mnemonic == "<" and st.conditions[0].passes is True
    inblock = next(r for r in t.resetters if r.citation == "MainProgram/Hmi line 4")
    assert not inblock.evaluable and "IF" in inblock.note


def test_evaluation_rules_unit():
    tree, _ = parse_rung("XIC(A)[XIO(B),LIM(0,C,10)]MEQ(D,3,1)OTE(Y);")
    rung = RungInfo(program="P", routine="R", kind="rung", number=0, text="", comment=None, tree=tree)
    y = next(i for i in rung.instructions() if i.mnemonic == "OTE")
    vals = {"a": 1.0, "b": 1.0, "c": 12.0, "d": 5.0}
    out = ft.evaluate_rung(rung, y.id, lambda ref: vals.get(ref.casefold()))
    assert out.power is False and out.results[tree[1].legs[1][0].id] is False
    vals["c"] = 4.0
    assert ft.evaluate_rung(rung, y.id, lambda ref: vals.get(ref.casefold())).power is True
    vals["d"] = 4.0                                          # 4 & 3 = 0 != 1 & 3
    assert ft.evaluate_rung(rung, y.id, lambda ref: vals.get(ref.casefold())).power is False
    assert ft.evaluate_rung(rung, y.id, lambda ref: None).power is None


def test_logic_not_imported_and_snapshot(ix):
    t = ft.build_fault_trace(None, "E-104", now=NOW, formats=["aml"])
    assert t.status == "logic_not_imported" and "TIA Openness" in t.message
    gx = ft.build_fault_trace(None, "E-104", now=NOW, formats=["gxworks_csv"])
    assert "no program logic" in gx.message
    ok = ft.build_fault_trace(ix, "E-104", values=live(Flt_Capper_Jam=1, Capper_Running=1, Cap_Present=0),
                              live_connected=True, now=NOW)
    snap = ft.snapshot(ok)
    assert snap["fault_code"] == "E-104" and snap["tag"] == "Flt_Capper_Jam"
    assert snap["policy_version"] == ft.POLICY_VERSION and snap["captured_at"] == NOW.isoformat()
    assert {"citation": "MainProgram/Faults rung 0", "condition": "XIO Cap_Present", "effect": "causing",
            "value": 0.0, "value_ts": (NOW - timedelta(seconds=2)).isoformat()} in snap["conditions"]
