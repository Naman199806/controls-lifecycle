"""Brief 225: the approval flow, cascade split, closing a period, copy forward and visibility (no database).

The org and the KPI values are fakes that follow docs/org-contract.md. All data is synthetic.
"""
from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

from store import goals as m
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.goals_fake import FakeGoals, MemRepo

goal_rules = pytest.importorskip("rules.goals")

TODAY = date(2027, 1, 20)
ADMIN, MGR, ANA, BEN, OUT = (uuid4() for _ in range(5))
PLANT, DEPT = uuid4(), uuid4()


class Org:
    boss = {MGR: ADMIN, ANA: MGR, BEN: MGR}

    def manager_of(self, u):
        return self.boss.get(u)

    def subtree(self, u, direct_only=False):
        direct = [k for k, v in self.boss.items() if v == u]
        if direct_only:
            return direct
        return direct + [x for d in direct for x in self.subtree(d)]

    def can_see(self, viewer, person):
        return viewer == person or person in self.subtree(viewer) or self.boss.get(person) == self.boss.get(viewer)

    def owners_of(self, kind, target):
        return [MGR] if (kind, target) == ("department", DEPT) else []


class Values:
    def __init__(self):
        self.points = [(date(2027, 1, 4), 100.0), (date(2027, 1, 11), 96.0), (date(2027, 1, 18), 92.0)]

    def series(self, kpi_key, owner_kind, owner_id):
        return self.points

    def kpis_for(self, user_id):
        return []


@pytest.fixture
def world():
    repo, values = MemRepo(), Values()

    def as_(user, today=TODAY):
        return m.Goals(repo, rules=goal_rules, org=Org(), values=values, actor=user, is_admin=user == ADMIN,
                       today=today, names={ADMIN: "Dana", MGR: "Mo", ANA: "Ana", BEN: "Ben", OUT: "Oz"}.get)

    return as_, repo


def goal(kind, owner, **kw):
    return {"owner_kind": kind, "owner_id": owner, "kpi_key": "downtime_minutes", "title": "Recover downtime",
            "unit": "min", "baseline": 100, "target": 60, **kw}


def test_person_proposes_manager_sends_back_then_accepts_with_history(world):
    as_, _ = world
    g = as_(ANA).create(goal("person", ANA))
    assert g.status == "proposed" and g.awaiting_id == MGR and g.due == date(2027, 3, 31)
    with pytest.raises(m.GoalForbidden):
        as_(ANA).respond(g.id, True)
    with pytest.raises(StoreInvalidInput):
        as_(MGR).respond(g.id, False, "")
    back = as_(MGR).respond(g.id, False, "Aim lower: 50")
    assert back.agreement == "sent_back" and back.awaiting_id == ANA
    again = as_(ANA).edit(g.id, {"target": 50}, "Agreed")
    assert again.agreement == "proposed" and again.awaiting_id == MGR
    done = as_(MGR).respond(g.id, True)
    assert done.agreement == "accepted" and done.status == "at_risk"       # trend ends near 51, target now 50
    assert done.projected == pytest.approx(51, abs=0.5)
    assert [e.action for e in as_(ANA).history(g.id)] == ["proposed", "sent_back", "changed", "accepted"]
    assert as_(ANA).history(g.id)[2].changes == {"target": [60.0, 50.0]}


def test_manager_sets_and_the_person_answers_and_a_change_reopens(world):
    as_, _ = world
    g = as_(MGR).create(goal("person", ANA))
    assert g.awaiting_id == ANA and g.person_name == "Ana"
    assert as_(ANA).respond(g.id, True).agreement == "accepted"
    changed = as_(MGR).edit(g.id, {"target": 40})
    assert changed.status == "proposed" and changed.awaiting_id == ANA


def test_only_the_line_of_reports_may_set_goals(world):
    as_, _ = world
    for who, data in ((ANA, goal("person", BEN)), (ANA, goal("company", uuid4())), (ANA, goal("department", DEPT))):
        with pytest.raises(m.GoalForbidden):
            as_(who).create(data)
    assert as_(MGR).create(goal("department", DEPT)).awaiting_id == ADMIN
    assert as_(ADMIN).create(goal("company", uuid4())).agreement == "accepted"


def test_split_cascades_and_the_sum_is_checked(world):
    as_, _ = world
    top = as_(ADMIN).create(goal("plant", PLANT, baseline=900, target=800))
    dept = as_(ADMIN).create(goal("department", DEPT, baseline=900, target=800, parent_goal_id=top.id,
                                  person_id=MGR))
    kids = as_(MGR).split(dept.id, [{"owner_kind": "person", "owner_id": ANA, "baseline": 500, "target": 450},
                                    {"owner_kind": "person", "owner_id": BEN, "baseline": 400, "target": 380}])
    assert [k.awaiting_id for k in kids] == [ANA, BEN] and {k.parent_goal_id for k in kids} == {dept.id}
    check = as_(MGR).cascade(dept.id)
    assert check.rule == "sum" and check.total == 830 and check.gap == 30 and not check.ok
    as_(MGR).edit(kids[1].id, {"target": 350})
    assert as_(MGR).cascade(dept.id).ok


def test_parents_must_be_bigger_groups_and_never_loop(world):
    as_, _ = world
    top = as_(ADMIN).create(goal("plant", PLANT))
    child = as_(ADMIN).create(goal("person", ANA, parent_goal_id=top.id))
    with pytest.raises(StoreInvalidInput):
        as_(ADMIN).edit(top.id, {"parent_goal_id": child.id})
    with pytest.raises(StoreInvalidInput):
        as_(ADMIN).create(goal("plant", PLANT, parent_goal_id=child.id))


def test_visibility_peers_only_when_the_company_turns_it_on(world):
    as_, repo = world
    top = as_(ADMIN).create(goal("plant", PLANT))
    mine = as_(MGR).create(goal("person", ANA, parent_goal_id=top.id))
    bens = as_(MGR).create(goal("person", BEN))
    ids = lambda u: {g.id for g in as_(u).visible_goals()}
    assert ids(ANA) == {top.id, mine.id}
    assert ids(MGR) == {top.id, mine.id, bens.id}
    assert ids(OUT) == {top.id}
    with pytest.raises(StoreNotFound):
        as_(ANA).get(bens.id)
    as_(ADMIN).save_settings("quarterly", True)
    assert bens.id in ids(ANA)
    with pytest.raises(m.GoalForbidden):
        as_(MGR).save_settings("yearly", False)


def test_checkin_is_the_owners_and_prefilled_with_the_movement(world):
    as_, _ = world
    g = as_(MGR).create(goal("person", ANA))
    with pytest.raises(StoreInvalidTransition):
        as_(ANA).check_in(g.id, "on_track", "early")
    as_(ANA).respond(g.id, True)
    pre = as_(ANA).prefill(g.id)
    assert (pre["value"], pre["previous"], pre["delta"]) == (92.0, 96.0, -4.0)
    assert "96 to 92" in pre["text"] and pre["health"] == "on_track"
    with pytest.raises(m.GoalForbidden):
        as_(MGR).check_in(g.id, "on_track", "x")
    as_(ANA).check_in(g.id, "at_risk", "Two jams")
    as_(ANA).check_in(g.id, "on_track", "Guide replaced")
    assert [c.note for c in as_(ANA).checkins(g.id)] == ["Guide replaced"]      # one per week


def test_closing_a_period_makes_it_read_only_and_copies_forward(world):
    as_, _ = world
    top = as_(ADMIN).create(goal("plant", PLANT))
    kid = as_(MGR).create(goal("person", ANA, parent_goal_id=top.id))
    as_(ANA).respond(kid.id, True)
    old = as_(ADMIN).current_period()
    with pytest.raises(m.GoalForbidden):
        as_(MGR).close_period(old.id)
    as_(ADMIN).close_period(old.id)
    for write in (lambda: as_(ANA).check_in(kid.id, "on_track", "x"), lambda: as_(MGR).edit(kid.id, {"target": 1}),
                  lambda: as_(MGR).create(goal("person", BEN, period_id=old.id))):
        with pytest.raises(StoreInvalidTransition):
            write()
    nxt = as_(ADMIN).open_period(date(2027, 4, 1))
    copies = as_(ADMIN).copy_forward(old.id, nxt.id)
    by_kind = {c.owner_kind: c for c in copies}
    assert by_kind["person"].parent_goal_id == by_kind["plant"].id
    assert by_kind["person"].baseline == 92.0 and by_kind["person"].awaiting_id == ANA
    assert by_kind["person"].due == date(2027, 6, 30)
    assert as_(ADMIN).copy_forward(old.id, nxt.id) == []


def test_milestone_goal_follows_its_project(world):
    as_, repo = world
    pid = uuid4()
    repo.projects[pid] = {"owner_id": ANA, "title": "Line 3 changeover", "status": "in_progress", "progress": 0.0}
    g = as_(ADMIN).create(goal("plant", PLANT, kpi_key=None, project_id=pid, baseline=0, target=1,
                               title="Changeover under 20 min", due=date(2027, 1, 25)))
    assert g.has_data and g.status == "on_track"
    assert as_(ADMIN, date(2027, 1, 30)).refresh([g])[0].status == "off_track"
    with pytest.raises(StoreInvalidInput):
        as_(ADMIN).create(goal("plant", PLANT, kpi_key=None))


def test_scorecard_has_goals_answers_overdue_tickets_and_changes(world):
    as_, repo = world
    g = as_(MGR).create(goal("person", ANA))
    repo.tickets.append({"owner_id": ANA, "number": 1042, "title": "Jam", "due_on": date(2027, 1, 18),
                         "priority": "high"})
    card = as_(ANA).scorecard()
    assert [x.id for x in card["goals"]] == [g.id] and [x.id for x in card["to_answer"]] == [g.id]
    assert card["overdue_tickets"][0]["number"] == 1042
    assert any("#1042" in c["text"] for c in card["changes"])


def test_the_fake_follows_the_contract():
    f = FakeGoals()
    tech = f.people["technician"]
    assert [g.owner_kind for g in f.goals_for(tech)] == ["person"]
    assert {g.owner_kind for g in f.goals_under(f.people["manager"])} == {"team", "person"}
    assert f.checkins(f.goals_for(f.people["manager"])[0].id)[0].health == "at_risk"
