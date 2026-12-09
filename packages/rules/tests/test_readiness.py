"""Line readiness (brief 126): deterministic score, ranked fixes, can / can't answer. Synthetic facts only."""
from __future__ import annotations

import pytest

from rules.readiness import (
    PART_WEIGHTS,
    LineFacts,
    MachineFacts,
    readiness_delta,
    score_line,
)


def machine(i: int, **kw) -> MachineFacts:
    base = dict(machine_id=f"m{i}", name=f"Machine {i}", has_manual=False, has_plc=False, parts_total=0,
                parts_matched=0, parts_stocked=0, fault_events=0, fault_months=0, has_guide=False)
    base.update(kw)
    return MachineFacts(**base)


def messy() -> LineFacts:
    return LineFacts(line_id="l1", line_name="Line 2", kpi_feed=False, steward_owner=False, steward_backup=False,
                     fault_months=0, machines=[
                         machine(1, name="Labeller", fault_events=14, fault_months=3, parts_total=10),
                         machine(2, name="Filler", fault_events=4, fault_months=2, parts_total=8, parts_matched=2),
                         machine(3, name="Capper", parts_total=5),
                     ])


def full() -> LineFacts:
    ms = [machine(i, has_manual=True, has_plc=True, parts_total=4, parts_matched=4, parts_stocked=4,
                  fault_events=5, fault_months=6, has_guide=True) for i in (1, 2)]
    return LineFacts(line_id="l1", line_name="Line 1", kpi_feed=True, steward_owner=True, steward_backup=True,
                     fault_months=6, machines=ms)


def test_weights_sum_to_100():
    assert sum(PART_WEIGHTS.values()) == 100


def test_complete_line_scores_100_and_has_no_fixes():
    r = score_line(full())
    assert r.score == 100
    assert r.fixes == []
    assert all(p.ratio == 1 for p in r.parts)


def test_messy_line_scores_low_and_every_part_shows_its_weight():
    r = score_line(messy())
    assert r.score < 20
    assert {p.key: p.weight for p in r.parts} == PART_WEIGHTS
    manuals = next(p for p in r.parts if p.key == "manuals")
    assert (manuals.have, manuals.total) == (0, 3)
    assert manuals.points == 0


def test_score_is_deterministic_and_bounded():
    a, b = score_line(messy()), score_line(messy())
    assert a == b
    assert 0 <= a.score <= 100


def test_empty_line_scores_zero_without_dividing_by_zero():
    r = score_line(LineFacts(line_id="x", line_name="Empty", kpi_feed=False, steward_owner=False,
                             steward_backup=False, fault_months=0, machines=[]))
    assert r.score == 0
    assert r.fixes[0].kind == "add_machines"


def test_manual_fix_ranked_by_answers_unlocked_and_worded_plainly():
    r = score_line(messy())
    top = r.fixes[0]
    assert (top.kind, top.machine_id) == ("upload_manual", "m1")
    assert top.unlocks == 14
    assert top.text == "Upload the manual for Labeller: 14 past faults would get a cited answer."
    manual_fixes = [f for f in r.all_fixes if f.kind == "upload_manual"]
    assert [f.machine_id for f in manual_fixes] == ["m1", "m2", "m3"]
    assert [f.unlocks for f in r.fixes] == sorted((f.unlocks for f in r.fixes), reverse=True)


def test_at_most_ten_fixes_and_ranks_are_1_to_n():
    r = score_line(messy())
    assert len(r.fixes) == 10
    assert [f.rank for f in r.fixes] == list(range(1, 11))
    assert r.fixes_total > 10


def test_fix_points_add_up_to_the_score_gain_of_applying_it():
    facts = messy()
    before = score_line(facts)
    fix = next(f for f in before.fixes if f.kind == "upload_manual" and f.machine_id == "m1")
    facts.machines[0] = machine(1, name="Labeller", fault_events=14, fault_months=3, parts_total=10, has_manual=True)
    after = score_line(facts)
    assert after.score - before.score == pytest.approx(fix.points, abs=1)
    assert all(not (f.kind == "upload_manual" and f.machine_id == "m1") for f in after.fixes)


def test_ties_break_by_points_then_name_so_order_is_stable():
    facts = full()
    facts.machines[0] = machine(1, name="Zeta", parts_total=4, parts_matched=4, parts_stocked=4, has_plc=True,
                                has_guide=True, fault_months=6)
    facts.machines[1] = machine(2, name="Alpha", parts_total=4, parts_matched=4, parts_stocked=4, has_plc=True,
                                has_guide=True, fault_months=6)
    r = score_line(facts)
    assert [f.machine_id for f in r.fixes if f.kind == "upload_manual"] == ["m2", "m1"]


def test_parts_fix_counts_unmatched_parts_and_stock_fix_counts_unstocked():
    facts = full()
    facts.machines[0] = machine(1, has_manual=True, has_plc=True, has_guide=True, fault_months=6, parts_total=6,
                                parts_matched=2, parts_stocked=1)
    r = score_line(facts)
    kinds = {f.kind: f for f in r.fixes}
    assert kinds["match_parts"].unlocks == 4
    assert "4 parts" in kinds["match_parts"].text
    assert kinds["add_spare_stock"].unlocks == 1


def test_line_level_fixes_kpi_stewards_history():
    r = score_line(LineFacts(line_id="l", line_name="L", kpi_feed=False, steward_owner=True, steward_backup=False,
                             fault_months=1, machines=[machine(1, has_manual=True, has_plc=True, has_guide=True,
                                                               parts_total=1, parts_matched=1, parts_stocked=1,
                                                               fault_events=3, fault_months=1)]))
    kinds = {f.kind for f in r.fixes}
    assert {"connect_kpi", "set_stewards", "import_fault_history"} <= kinds
    stewards = next(f for f in r.fixes if f.kind == "set_stewards")
    assert "backup" in stewards.text


def test_can_and_cannot_answer_per_machine_in_plain_words():
    r = score_line(messy())
    lab = next(m for m in r.machines if m.machine_id == "m1")
    assert any("past faults" in c.text for c in lab.can)
    assert any("manual" in c.text and "cite" in c.text.lower() for c in lab.cannot)
    assert lab.cannot[0].fix_kind in {"upload_manual", "load_plc", "match_parts", "add_spare_stock", "add_guide"}
    good = score_line(full()).machines[0]
    assert good.cannot == []
    assert len(good.can) >= 5


def test_delta_reports_gain_and_fixes_closed():
    facts = messy()
    before = score_line(facts)
    facts.machines[0] = machine(1, name="Labeller", fault_events=14, fault_months=3, parts_total=10, has_manual=True)
    after = score_line(facts)
    d = readiness_delta(before, after)
    assert d.gain == after.score - before.score > 0
    assert d.before == before.score and d.after == after.score
    assert any("Labeller" in t for t in d.closed)
    assert d.parts["manuals"] > 0


def test_negative_or_inconsistent_counts_are_clamped():
    m = machine(1, parts_total=2, parts_matched=5, parts_stocked=9, fault_months=99)
    r = score_line(LineFacts(line_id="l", line_name="L", kpi_feed=False, steward_owner=False,
                             steward_backup=False, fault_months=99, machines=[m]))
    assert 0 <= r.score <= 100
