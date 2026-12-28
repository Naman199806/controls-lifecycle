"""rules.signal_groups (brief 365): what may share one approval. Synthetic plant."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from rules import signal_groups as sg

NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
ROLES = (("State", "1"), ("GoodCount", "10"), ("RejectCount", "0"), ("FaultCode", ""))


def v(value, *, changed=5, watched=600):
    return sg.Value(value, NOW - timedelta(seconds=1), NOW - timedelta(seconds=changed),
                    NOW - timedelta(seconds=watched))


def plant(*names, spelled=None):
    """One source with the four usual tags for each machine; ``spelled`` = how the PLC writes a name."""
    machines = [sg.Machine(f"m{i}", n) for i, n in enumerate(names)]
    tags, values = [], {}
    for m in machines:
        for leaf, value in ROLES:
            path = (spelled or {}).get(m.name, m.name)
            t = sg.Tag("c1", f"ns=2;s={path}.{leaf}", f"Line/{path}.{leaf}")
            tags.append(t)
            values[("c1", t.address)] = v(value)
    return tags, machines, values


def build(tags, machines, values, approved=(), known=lambda n: None):
    return sg.build(tags, machines, approved, values, now=NOW, known=known)


def test_one_group_per_signal_on_machines_of_one_kind():
    plan = build(*plant("Filler 1", "Filler 2", "Filler 3", "Capper 1", "Capper 2"))
    assert not plan.names and not plan.singles
    fillers = [g for g in plan.groups if g.kind == "Filler"]
    assert [g.role for g in fillers] == ["run_state", "good_count", "reject_count", "fault_code"]
    assert [i.machine_id for i in fillers[0].items] == ["m0", "m1", "m2"]
    assert len(plan.groups) == 8


def test_one_of_a_kind_machines_built_the_same_way_share_a_group():
    plan = build(*plant("Filler", "Capper", "Labeler"))
    assert [(g.role, g.kind, len(g.items)) for g in plan.groups] == [
        ("run_state", None, 3), ("good_count", None, 3), ("reject_count", None, 3), ("fault_code", None, 3)]


def test_a_name_that_is_not_certain_is_a_question_and_a_person_answer_settles_it():
    tags, machines, values = plant("Filler", "Capper", spelled={"Capper": "Caper"})
    plan = build(tags, machines, values)
    assert [(q.name, len(q.items), q.closest) for q in plan.names] == [("Caper", 4, "m1")]
    assert all(len(g.items) == 1 for g in plan.groups)
    after = build(tags, machines, values, known=lambda n: "m1" if n == "Caper" else None)
    assert not after.names and all(len(g.items) == 2 for g in after.groups)


def test_spaces_case_and_punctuation_are_not_a_different_name():
    plan = build(*plant("Date coder", "Case packer", spelled={"Date coder": "Datecoder", "Case packer": "Case-packer"}))
    assert not plan.names and len(plan.groups[0].items) == 2


def test_two_candidates_go_one_by_one():
    tags, machines, values = plant("Filler", "Capper", "Labeler")
    extra = sg.Tag("c1", "x", "Line/Filler.Status")
    values[("c1", "x")] = v("1")
    plan = build([*tags, extra], machines, values)
    two = [i for i in plan.singles if i.why[0].code == "two_candidates"]
    assert {i.tag for i in two} == {"State", "Status"} and {i.machine_id for i in two} == {"m0"}
    assert len(next(g for g in plan.groups if g.role == "run_state").items) == 2


def test_a_tag_named_unlike_its_neighbours_goes_alone_with_why():
    tags, machines, values = plant("Filler", "Capper", "Labeler")
    tags = [t for t in tags if t.name != "Line/Labeler.State"]
    tags.append(sg.Tag("c1", "s", "Line/Labeler.Status"))
    values[("c1", "s")] = v("1")
    one, = build(tags, machines, values).singles
    assert one.why[0].code == "differs_name" and one.why[0].data == {"tag": "Status", "usual": "State", "count": 2}


def test_words_where_the_others_have_numbers_differ():
    tags, machines, values = plant("Filler", "Capper", "Labeler")
    values[("c1", "ns=2;s=Labeler.State")] = v("running")
    one, = build(tags, machines, values).singles
    assert [w.code for w in one.why] == ["differs_value"]


def test_a_value_the_signal_cannot_show_goes_alone():
    tags, machines, values = plant("Filler", "Capper", "Labeler")
    values[("c1", "ns=2;s=Filler.State")] = v("17")
    values[("c1", "ns=2;s=Capper.GoodCount")] = v("-3")
    plan = build(tags, machines, values)
    assert {(i.machine_id, i.role, i.why[0].code) for i in plan.singles} == {
        ("m0", "run_state", "bad_value"), ("m1", "good_count", "bad_value")}


def test_a_name_that_only_reads_like_a_signal_is_a_guess():
    machines = [sg.Machine("m0", "Filler")]
    plan = build([sg.Tag("c1", "a", "Line/Filler.Total")], machines, {("c1", "a"): v("4")})
    assert plan.singles[0].why[0].code == "uncertain_name" and not plan.groups


def test_a_flat_tag_name_asks_for_the_machine():
    plan = build([sg.Tag("c1", "a", "FillerState")], [sg.Machine("m0", "Filler")], {})
    assert plan.singles[0].why[0].code == "no_machine"


def test_running_with_a_still_counter_holds_the_group_and_names_the_machine():
    tags, machines, values = plant("Filler", "Capper")
    values[("c1", "ns=2;s=Filler.State")] = v("1", changed=300)
    values[("c1", "ns=2;s=Filler.GoodCount")] = v("10", changed=300)
    plan = build(tags, machines, values)
    assert {k: w.code for k, w in plan.disagreements.items()} == {"m0": "still"}
    by_role = {g.role: g for g in plan.groups}
    assert sg.held_back(by_role["run_state"], plan, {"m0", "m1"}, set()) == [("m0", "still")]
    assert sg.held_back(by_role["run_state"], plan, {"m1"}, set()) == []            # taken out: the rest can go
    assert sg.held_back(by_role["fault_code"], plan, {"m0", "m1"}, set()) == []


def test_counting_while_stopped_is_a_disagreement_and_an_idle_still_machine_is_not():
    assert sg.disagreement(v("0", changed=300), v("12", changed=5), {}, NOW) == "counting"
    assert sg.disagreement(v("2", changed=300), v("12", changed=300, watched=300), {}, NOW) is None
    assert sg.disagreement(v("1", changed=300), v("12", changed=30), {}, NOW) is None
    slow = {"ideal_cycle_seconds": 120}
    assert sg.disagreement(v("1", changed=300), v("2", changed=300), {}, NOW, slow["ideal_cycle_seconds"]) is None


def test_no_value_and_a_source_not_read_hold_the_group():
    tags, machines, values = plant("Filler", "Capper")
    del values[("c1", "ns=2;s=Capper.State")]
    plan = build(tags, machines, values)
    state = next(g for g in plan.groups if g.role == "run_state")
    assert len(state.items) == 2 and sg.held_back(state, plan, {"m0", "m1"}, set()) == [("m1", "no_value")]
    assert sg.held_back(state, plan, {"m0"}, {"c1"}) == [("m0", "not_read")]


def test_a_new_machine_of_a_known_kind_is_offered_the_choices_not_approved():
    tags, machines, values = plant("Filler 1", "Filler 2", "Filler 3")
    chosen = {"running": [5], "stopped": [0]}
    approved = [sg.Approved("c1", f"ns=2;s=Filler {n}.State", f"m{n - 1}", "run_state", chosen, "a1") for n in (1, 2)]
    for n, value in ((1, "5"), (2, "5"), (3, "5")):
        values[("c1", f"ns=2;s=Filler {n}.State")] = v(value)
    plan = build(tags, machines, values, approved)
    state = next(g for g in plan.groups if g.role == "run_state")
    assert [i.machine_id for i in state.items] == ["m2"] and state.kind == "Filler"
    assert state.choices == chosen                       # 5 means running here, so it is not a value out of range


def test_the_same_tags_give_the_same_plan_in_any_order():
    tags, machines, values = plant("Filler", "Capper", "Labeler", spelled={"Capper": "Caper"})
    assert build(tags, machines, values) == build(list(reversed(tags)), list(reversed(machines)), values)
