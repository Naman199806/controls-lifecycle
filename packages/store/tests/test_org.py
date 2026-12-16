"""store.org pure behaviour (brief 223): subtree visibility, cycles, moves and dotted-line slices. No database."""
from __future__ import annotations

import pytest

from store import org
from store.errors import StoreInvalidInput
from store.org_fake import FakeOrg


def mini() -> org.OrgSnapshot:
    """boss -> pm -> (mgr -> tech), qe; a vacant seat sits between pm and op."""
    def pos(pid, person, parent, dept="production"):
        return org.Position(pid, person, pid, f"dept-{dept}", "plant-a", "individual", parent)

    return org.OrgSnapshot(
        departments=[org.Department(f"dept-{k}", k, n, "company", None, False) for k, n in org.DEPARTMENTS],
        positions=[pos("boss", "u-boss", None), pos("pm", "u-pm", "boss"), pos("mgr", "u-mgr", "pm"),
                   pos("tech", "u-tech", "mgr", "maintenance"), pos("qe", "u-qe", "pm", "quality"),
                   pos("gap", None, "pm"), pos("op", "u-op", "gap"), pos("po", "u-po", "boss")],
        dotted=[org.DottedLine("tech", "line", "l1"), org.DottedLine("qe", "project", "pr1")],
        ownerships=[org.Ownership("po", "line", "l1"), org.Ownership("mgr", "machine", "m1")],
        project_owners={"pr1": "u-po"}, admins={"u-admin"}, operations={"u-ops"},
    )


def test_see_self_and_solid_subtree_only():
    o = mini()
    assert o.can_see("u-pm", "u-pm") and o.can_see("u-pm", "u-tech") and o.can_see("u-boss", "u-op")
    assert not o.can_see("u-mgr", "u-qe")          # peer
    assert not o.can_see("u-tech", "u-mgr")        # above
    assert not o.can_see("u-stranger", "u-tech")


def test_admins_and_operations_see_everyone():
    o = mini()
    assert o.can_see("u-admin", "u-boss") and o.can_see("u-ops", "u-tech")


def test_dotted_line_owner_gets_the_slice_not_the_scorecard():
    o = mini()
    assert not o.can_see("u-po", "u-tech")
    assert o.slices("u-po", "u-tech") == [("line", "l1")]
    assert o.slices("u-po", "u-qe") == [("project", "pr1")]
    assert o.slices("u-po", "u-mgr") == []
    assert o.slices("u-mgr", "u-qe") == []


def test_subtree_skips_vacant_seats():
    o = mini()
    assert set(o.subtree("u-pm")) == {"u-mgr", "u-tech", "u-qe", "u-op"}
    assert set(o.subtree("u-pm", direct_only=True)) == {"u-mgr", "u-qe", "u-op"}
    assert o.manager_of("u-op") == "u-pm"
    assert o.manager_of("u-boss") is None and o.subtree("u-nobody") == []


def test_owners_and_department():
    o = mini()
    assert o.owners_of("line", "l1") == ["u-po"]
    assert [x.target_id for x in o.owned_by("u-mgr")] == ["m1"]
    assert o.department_of("u-tech").key == "maintenance" and o.department_of("u-nobody") is None


@pytest.mark.parametrize("child,parent,cycle", [("pm", "tech", True), ("pm", "pm", True), ("tech", "qe", False),
                                                ("mgr", None, False)])
def test_cycles_are_detected(child, parent, cycle):
    assert org.would_cycle({p.id: p.reports_to_position_id for p in mini().positions}, child, parent) is cycle


def test_moving_a_manager_moves_the_subtree():
    o = mini().with_parent("mgr", "qe")
    assert set(o.subtree("u-qe")) == {"u-mgr", "u-tech"}
    with pytest.raises(StoreInvalidInput):
        mini().with_parent("pm", "tech")


def test_a_cycle_already_in_the_data_does_not_hang():
    o = mini()
    o2 = org.OrgSnapshot(positions=[org.Position("a", "u-a", "a", None, None, "lead", "b"),
                                    org.Position("b", "u-b", "b", None, None, "lead", "a")])
    assert o2.subtree("u-a") == ["u-b"] and o2.manager_of("u-a") == "u-b" and o.subtree("u-tech") == []


def test_fake_org_has_about_forty_people_two_plants_all_departments_and_dotted_lines():
    f = FakeOrg()
    people = [p.person_id for p in f.positions if p.person_id]
    assert 36 <= len(people) <= 44 and len(set(people)) == len(people)
    assert len({p.plant_id for p in f.positions if p.plant_id}) == 2
    assert {f.department_of(u).key for u in people if f.department_of(u)} == {k for k, _ in org.DEPARTMENTS}
    assert len(f.dotted) >= 3
    top = [u for u in people if f.manager_of(u) is None]
    assert len(top) >= 1
    for u in people:                                   # no cycles in the sample
        assert u not in f.subtree(u)


def test_web_sample_names_the_same_people():
    import re
    from pathlib import Path
    ts = (Path(__file__).resolve().parents[3] / "apps/web/features/org/fake.ts").read_text(encoding="utf-8")
    assert set(re.findall(r'"([a-z.]+)@sample\.example"', ts)) == {
        p.email.split("@")[0] for p in FakeOrg().people.values()}
