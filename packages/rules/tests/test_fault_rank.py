"""rules.fault_rank (brief 108): every fault finds its fix, in a fixed order, and each item says why it ranks there."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from rules import fault_rank as fr


def ts(day: int) -> datetime:
    return datetime(2026, 11, day, 8, 0, tzinfo=timezone.utc)


OEM = fr.OemEntry(ref="pub-1", code="F214", meaning="Servo following error", remedy="Check encoder cable",
                  origin="oem", source_label="Published by Krones", model="FX-200")
TABLE = fr.OemEntry(ref="fc-1", code="F-214", meaning="Following error", remedy="Re-seat encoder plug",
                    origin="rule", source_label="Servo manual.pdf", document_id="doc-1", page=45)
AI_ROW = fr.OemEntry(ref="fc-2", code="f 214", meaning="Following error", remedy="Retune axis", origin="ai",
                     source_label="Servo manual.pdf", document_id="doc-1", page=46)


def fix(i: str, text: str, day: int, code: str = "F214", same_machine: bool = True, failed: int = 0) -> fr.PlantFix:
    return fr.PlantFix(incident_id=i, title=f"Stop {i}", fault_code=code, fix_text=text, resolved_at=ts(day),
                       same_machine=same_machine, failed_tries=failed)


def test_code_key_ignores_case_and_punctuation():
    assert fr.code_key(" f-214 ") == fr.code_key("F214") == fr.code_key("F 214") == "F214"
    assert fr.code_key(None) is None and fr.code_key("--") is None


def test_oem_entries_first_then_plant_fixes_then_manual_pages():
    r = fr.rank("F214",
                manual=[fr.ManualHit(document_id="doc-2", title="Electrical manual", page=12, quote="F214 see p. 80")],
                plant=[fix("i1", "Replaced encoder cable", 3)],
                oem=[AI_ROW, TABLE, OEM])
    assert [i.tier for i in r.items] == ["oem", "oem", "oem", "plant", "manual"]
    assert [i.ref for i in r.items[:3]] == ["pub-1", "fc-1", "fc-2"]           # OEM publication, fault table, AI row
    assert [i.position for i in r.items] == [1, 2, 3, 4, 5]
    assert r.policy_version == fr.POLICY_VERSION and r.source == fr.SOURCE
    assert r.code == "F214"


def test_every_item_says_why_it_ranks_there():
    r = fr.rank("F214", oem=[OEM, TABLE, AI_ROW], plant=[fix("i1", "Replaced encoder cable", 3)],
                manual=[fr.ManualHit(document_id="doc-2", title="Electrical manual", page=12, quote="F214")])
    reasons = [i.reason for i in r.items]
    assert reasons[0] == "OEM fault-code entry: published by Krones for FX-200, ranked first"
    assert reasons[1] == "OEM fault-code entry: fault table in Servo manual.pdf p. 45, confirmed by a person"
    assert reasons[2].startswith("OEM fault-code entry read by AI from Servo manual.pdf p. 46")
    assert reasons[3] == "Plant fix: fixed F214 here 1 time, last on 2026-11-03"
    assert reasons[4] == "Manual page: Electrical manual p. 12 mentions F214"
    assert all(i.reason and i.source for i in r.items)


def test_plant_fixes_most_successful_then_most_recent():
    r = fr.rank("F214", plant=[
        fix("a", "Re-seated encoder plug", 1),
        fix("b", "Replaced encoder cable", 20),
        fix("c", "re-seated  encoder plug.", 10),        # same fix, spelled differently: counts twice
        fix("d", "Retuned the axis", 25),                 # newest, but only once
        fix("e", "Swapped drive", 15, failed=0),
    ])
    titles = [i.title for i in r.items]
    assert titles[0] == "Re-seated encoder plug" or titles[0] == "re-seated  encoder plug."
    assert r.items[0].times_fixed == 2 and r.items[0].last_fixed_on == "2026-11-10"
    assert r.items[0].incident_ids == ("c", "a")                                         # newest first
    assert [i.last_fixed_on for i in r.items[1:]] == ["2026-11-25", "2026-11-20", "2026-11-15"]
    assert r.items[0].reason == "Plant fix: fixed F214 here 2 times, last on 2026-11-10"


def test_fixes_that_needed_failed_tries_rank_below_clean_ones_with_the_same_count():
    r = fr.rank("F214", plant=[fix("a", "Cable", 10, failed=3), fix("b", "Plug", 5, failed=0)])
    assert [i.title for i in r.items] == ["Plug", "Cable"]
    assert "3 failed tries before it" in r.items[1].reason


def test_other_codes_are_left_out_and_same_machine_breaks_ties():
    r = fr.rank("F214", plant=[fix("x", "Unrelated", 9, code="E-101"), fix("m", "Model fix", 5, same_machine=False),
                                fix("s", "Machine fix", 5)])
    assert [i.title for i in r.items] == ["Machine fix", "Model fix"]
    assert r.items[1].reason.endswith("(same model, another machine)")


def test_without_a_code_nothing_is_filtered_out():
    r = fr.rank(None, plant=[fix("x", "Unrelated", 9, code="E-101")])
    assert r.code is None and [i.title for i in r.items] == ["Unrelated"]
    assert r.items[0].reason == "Plant fix: fixed this here 1 time, last on 2026-11-09"


def test_manual_pages_already_cited_by_a_fault_table_row_are_not_repeated():
    r = fr.rank("F214", oem=[TABLE], manual=[fr.ManualHit("doc-1", "Servo manual.pdf", 45, "F214 ..."),
                                             fr.ManualHit("doc-1", "Servo manual.pdf", 9, "F214 index"),
                                             fr.ManualHit("doc-0", "A manual", 3, "F214")])
    assert [(i.tier, i.page) for i in r.items] == [("oem", 45), ("manual", 3), ("manual", 9)]


def test_oem_rows_for_other_codes_and_duplicates_are_dropped():
    r = fr.rank("F214", oem=[OEM, fr.OemEntry(ref="pub-9", code="E-1", meaning="x", origin="oem",
                                              source_label="Published by Krones"), OEM])
    assert [i.ref for i in r.items] == ["pub-1"]


def test_limit_and_deterministic_order():
    many = [fix(str(i), f"Fix {i}", 1 + i % 20) for i in range(40)]
    a = fr.rank("F214", plant=many, limit=10)
    b = fr.rank("F214", plant=list(reversed(many)), limit=10)
    assert len(a.items) == 10 and a == b


def test_bad_inputs_are_refused():
    with pytest.raises(fr.FaultRankInputError):
        fr.rank("F214", oem=[fr.OemEntry(ref="x", code="F214", origin="guess", source_label="?")])
    with pytest.raises(fr.FaultRankInputError):
        fr.rank("F214", limit=0)


def test_no_verdict_words():
    r = fr.rank("F214", oem=[OEM], plant=[fix("a", "Cable", 1)])
    text = " ".join(f"{i.reason} {i.title} {i.detail or ''}" for i in r.items).lower()
    assert "compatible" not in text and "safe to install" not in text
