"""Logic diff (brief 97): program/routine/rung/tag/module level diff of two L5X exports.

Synthetic fixtures plc_change_v1.L5X / plc_change_v2.L5X (built from the brief 92 capper program). v2 changes:
rung 3 logic, rung 5 alarm bit 12 -> 14, rungs 6/7 swapped (reorder), rung 9 replaced by a new alarm rung,
rung 1 comment only, ST line 2 compare, ST line 0 comment only, routine Diag added, Jam_Tmr.PRE 3000 -> 1500,
Torque_Limit 12.5 -> 15.0, Alarm_Word runtime value (written by logic), Jam_Tmr.ACC (runtime), Startup_Delay
added, Cap_Eye alias Local:1:I.Data.5 -> .6, AI_Slot3 firmware 3.1 -> 3.2, DI_Slot4 added.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from parser import L5XParseError
from parser.formats.logic_diff import LogicDiff, diff_logic, normalize_rung

FIX = Path(__file__).parent / "fixtures"
V1 = (FIX / "plc_change_v1.L5X").read_bytes()
V2 = (FIX / "plc_change_v2.L5X").read_bytes()


@pytest.fixture(scope="module")
def d() -> LogicDiff:
    return diff_logic(V1, V2)


def rung(d, routine, change, number=None):
    out = [r for r in d.rungs if r.routine == routine and r.change == change
           and (number is None or number in (r.after_number, r.before_number))]
    assert out, f"no {change} rung {number} in {routine}: {[(r.routine, r.change, r.before_number, r.after_number) for r in d.rungs]}"
    return out[0]


def test_same_file_has_no_changes():
    d = diff_logic(V1, V1)
    assert d.is_empty
    assert d.counts()["rungs_changed"] == 0 and d.noise == {}


def test_changed_rung_has_before_and_after_text(d):
    r = rung(d, "Faults", "changed", 3)
    assert r.before_text == "GRT(Torque_Raw,Torque_Limit)OTE(Flt_Overtorque);"
    assert r.after_text == "XIC(Capper_Running)GRT(Torque_Raw,Torque_Limit)OTE(Flt_Overtorque);"
    assert r.citation == "MainProgram/Faults rung 3"
    assert not r.noise


def test_added_and_removed_rungs(d):
    removed = rung(d, "Faults", "removed", 9)
    added = rung(d, "Faults", "added", 9)
    assert removed.after_text is None and "MOV(104,Alarm_Word)" in removed.before_text
    assert added.before_text is None and added.after_text == "XIC(Flt_LowAir)OTE(Alarm[13]);"
    assert removed.citation == "MainProgram/Faults rung 9 (removed)"


def test_reorder_and_comment_only_are_noise(d):
    moved = [r for r in d.rungs if r.change == "moved"]
    assert len(moved) == 1 and moved[0].noise
    comment = [r for r in d.rungs if r.change == "comment"]
    assert {(r.routine, r.after_number) for r in comment} == {("Faults", 1), ("Hmi", 0)}
    assert all(r.noise for r in comment)
    assert d.noise == {"comment_only": 2, "reordered": 1, "runtime_values": 2}
    shown = d.to_dict()
    assert all(not r["noise"] for r in shown["rungs"])
    full = d.to_dict(include_noise=True)
    assert len(full["rungs"]) == len(shown["rungs"]) + 3


def test_filters_can_be_turned_off():
    d = diff_logic(V1, V2, ignore_comments=False, ignore_reorder=False)
    assert d.noise.get("comment_only", 0) == 0 and d.noise.get("reordered", 0) == 0
    assert sum(r.change in ("comment", "moved") and not r.noise for r in d.rungs) == 3


def test_structured_text_lines(d):
    r = rung(d, "Hmi", "changed", 2)
    assert r.kind == "line" and "Air_Min - 0.2" in r.after_text
    assert r.citation == "MainProgram/Hmi line 2"


def test_routine_added(d):
    assert [(s.kind, s.name, s.change) for s in d.structure] == [("routine", "MainProgram/Diag", "added")]
    assert rung(d, "Diag", "added", 0).after_text == "XIC(S:FS)RES(Startup_Delay);"


def test_tag_presets_and_setpoints(d):
    by = {(t.name, t.field): t for t in d.tags}
    pre = by[("Jam_Tmr", "PRE")]
    assert (pre.change, pre.before, pre.after, pre.category) == ("changed", "3000", "1500", "preset")
    sp = by[("Torque_Limit", "value")]
    assert (sp.before, sp.after, sp.category) == ("12.5", "15.0", "setpoint")
    assert by[("Jam_Tmr", "ACC")].noise                            # accumulated value: runtime, never a change
    assert by[("Alarm_Word", "value")].noise                       # the logic writes it: runtime value
    assert by[("Startup_Delay", "tag")].change == "added"


def test_io_configuration(d):
    alias = next(t for t in d.tags if t.name == "Cap_Eye")
    assert (alias.field, alias.before, alias.after, alias.category) == (
        "alias_for", "Local:1:I.Data.5", "Local:1:I.Data.6", "io")
    mods = {m.name: m for m in d.modules}
    assert mods["DI_Slot4"].change == "added" and mods["DI_Slot4"].after["catalog_number"] == "1756-IB16"
    assert mods["AI_Slot3"].change == "changed"
    assert mods["AI_Slot3"].fields == {"firmware": ["3.001", "3.002"]}


def test_alarm_bits(d):
    got = {(a.operand, a.change) for a in d.alarms}
    assert ("Alarm[12]", "removed") in got
    assert ("Alarm[14]", "added") in got and ("Alarm[13]", "added") in got
    a14 = next(a for a in d.alarms if a.operand == "Alarm[14]")
    assert a14.citations == ["MainProgram/Faults rung 5"]
    assert rung(d, "Faults", "changed", 5).alarm_related


def test_counts_and_json(d):
    c = d.counts()
    assert c["rungs_added"] == 2 and c["rungs_removed"] == 1 and c["rungs_changed"] == 3
    assert c["tags_changed"] >= 3 and c["modules_changed"] == 2 and c["alarm_bits_changed"] == 3
    blob = json.dumps(d.to_dict())
    assert d.to_dict()["controller_before"] == "Capper_Cell"
    assert len(blob) < 50_000


def test_line_ending_and_whitespace_do_not_count():
    assert normalize_rung("XIC(a) OTE(b) ;") == normalize_rung("XIC(a)OTE(b);")
    crlf = V1.replace(b"\n", b"\r\n")
    assert diff_logic(V1, crlf).is_empty


def test_bad_input_raises_the_l5x_error():
    with pytest.raises(L5XParseError):
        diff_logic(V1, b"<not-an-l5x/>")


def test_entity_expansion_is_refused():
    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><RSLogix5000Content>&a;</RSLogix5000Content>'
    with pytest.raises(Exception):
        diff_logic(V1, evil)


def test_large_diff_is_capped():
    rungs = "".join(f'<Rung Number="{i}" Type="N"><Text><![CDATA[XIC(A{i})OTE(B{i});]]></Text></Rung>'
                    for i in range(3000))
    big = V1.replace(b'<Routine Name="Hmi" Type="ST">',
                     f'<Routine Name="Big" Type="RLL"><RLLContent>{rungs}</RLLContent></Routine>'
                     '<Routine Name="Hmi" Type="ST">'.encode())
    d = diff_logic(V1, big, max_rung_changes=500)
    assert len(d.rungs) == 500 and d.truncated
    assert d.counts()["rungs_added"] == 3000
