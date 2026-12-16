"""Brief 226: subtree aggregation, the slip rules, visibility with dotted lines, and no ranking of people."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
from my_team_fake import TODAY, FakeReader, checkin, goal, series

from rules import my_team as mt


@pytest.fixture
def r():
    return FakeReader()


def rows(out):
    return {x["user_id"]: x for x in out["rows"]}


def test_direct_shows_one_row_per_direct_report_with_counts_and_work(r):
    out = mt.team(r, "mia", today=TODAY)
    got = rows(out)
    assert set(got) == {"leo", "ana"}
    leo = got["leo"]
    assert leo["goals"] == {"on_track": 0, "at_risk": 0, "off_track": 1}          # a proposed goal is not counted
    assert leo["overdue_tickets"] == 1 and leo["projects_at_risk"] == 1 and leo["reports"] == 1
    assert leo["last_checkin"] == "2026-12-13"
    assert leo["kpis"][0]["name"] == "MTTR" and leo["kpis"][0]["value"] == 52.0


def test_everyone_under_me_and_filters(r):
    assert set(rows(mt.team(r, "plant", scope="all", today=TODAY))) == {"mia", "leo", "tom", "ana", "quinn", "quin2"}
    assert set(rows(mt.team(r, "plant", scope="all", department="d-quality", today=TODAY))) == {"quinn", "quin2"}
    assert set(rows(mt.team(r, "plant", scope="all", level="individual", today=TODAY))) == {"tom", "ana", "quin2"}
    assert rows(mt.team(r, "plant", scope="all", plant="P2", today=TODAY)) == {}


def test_rows_are_by_name_never_by_score_and_page_by_cursor(r):
    first = mt.team(r, "plant", scope="all", limit=4, today=TODAY)
    second = mt.team(r, "plant", scope="all", limit=4, cursor=first["next_cursor"], today=TODAY)
    names = [x["name"] for x in first["rows"] + second["rows"]]
    assert names == sorted(names) and len(names) == 6 and second["next_cursor"] is None


def test_expand_a_report_only_inside_my_subtree(r):
    assert set(rows(mt.team(r, "plant", manager_id="mia", today=TODAY))) == {"leo", "ana"}
    for outsider in ("pat", "boss"):
        with pytest.raises(mt.NotVisible):
            mt.team(r, "mia", manager_id=outsider, today=TODAY)


def test_goal_off_track_needs_two_checkins_running():
    g = goal("g", "u", "off_track")
    assert mt.goal_slip(g, "MTTR", [checkin(9, "off_track"), checkin(2, "off_track")])
    assert mt.goal_slip(g, "MTTR", [checkin(2, "off_track"), checkin(9, "off_track")])      # any order
    assert mt.goal_slip(g, "MTTR", [checkin(9, "on_track"), checkin(2, "off_track")]) is None
    assert mt.goal_slip(g, "MTTR", [checkin(16, "off_track"), checkin(9, "off_track"), checkin(2, "at_risk")]) is None
    assert mt.goal_slip(g, "MTTR", [checkin(2, "off_track")]) is None


def test_kpi_worsening_needs_three_weeks_running_and_a_direction():
    assert mt.kpi_slip("MTTR", "down", series(40, 44, 48, 52))
    assert mt.kpi_slip("OEE", "up", series(80, 78, 76, 74))
    assert mt.kpi_slip("OEE", "up", series(40, 44, 48, 52)) is None
    assert mt.kpi_slip("MTTR", "down", series(40, 44, 44, 52)) is None                      # flat is not worse
    assert mt.kpi_slip("MTTR", "down", series(44, 48, 52)) is None                          # two changes only
    assert mt.kpi_slip("MTTR", "down", series(40, None, 48, 52)) is None                    # a gap breaks the run
    assert mt.kpi_slip("MTTR", None, series(40, 44, 48, 52)) is None                        # no direction: no claim


def test_no_checkin_in_three_weeks():
    g = [goal("g", "u")]
    assert mt.checkin_slip(g, {"g": [checkin(22)]}, TODAY).startswith("No check-in in 3 weeks")
    assert mt.checkin_slip(g, {"g": []}, TODAY)
    assert mt.checkin_slip(g, {"g": [checkin(21)]}, TODAY) is None
    assert mt.checkin_slip([], {}, TODAY) is None                                            # no goals, nothing to check in
    assert mt.checkin_slip([goal("p", "u", "proposed")], {}, TODAY) is None


def test_rollup_by_department_names_every_slip_with_a_reason(r):
    out = mt.rollup(r, "plant", today=TODAY)
    depts = {d["id"]: d for d in out["departments"]}
    maint = depts["d-maintenance"]
    assert maint["people"] == 4
    assert maint["goals"] == {"on_track": 1, "at_risk": 1, "off_track": 2}
    mttr = next(k for k in maint["kpis"] if k["key"] == "mttr")
    assert mttr["owners"] == 1 and mttr["worsening"] == 1
    mtbf = next(k for k in maint["kpis"] if k["key"] == "mtbf")
    assert mtbf["no_data"] == 1
    kinds = {(s["user_id"], s["kind"]) for s in out["slips"]}
    assert kinds == {("leo", "goal_off_track"), ("leo", "kpi_worsening"), ("tom", "no_checkin")}
    assert all(s["reason"] for s in out["slips"])


def test_projects_under_me_subtree_and_dotted_slice(r):
    mine = {p["id"]: p for p in mt.projects_under(r, "mia", today=TODAY)["projects"]}
    assert set(mine) == {"pr-leo", "pr-ana", "pr-tom-l9", "pr-tom-l1", "pr-done"}
    assert mine["pr-ana"]["goals"] == [{"id": "g-ana", "title": "MTTR"}] and mine["pr-leo"]["health"] == "off_track"
    pats = {p["id"]: p for p in mt.projects_under(r, "pat", today=TODAY)["projects"]}
    assert set(pats) == {"pr-tom-l9"} and pats["pr-tom-l9"]["via"] == "dotted"             # that line only
    late = {p["id"]: p for p in mt.projects_under(r, "quinn", today=TODAY)["projects"]}["pr-q"]
    assert late["overdue"] and late["health"] == "at_risk" and "overdue" in late["risk_reason"].lower()


def test_dotted_line_shows_the_slice_and_nothing_else(r):
    out = mt.team(r, "pat", today=TODAY)
    assert out["rows"] == []
    assert out["dotted"] == [{"user_id": "tom", "name": "Tom", "target_kind": "line", "target_id": "L9",
                              "projects": [{"id": "pr-tom-l9", "title": "pr-tom-l9"}], "overdue_tickets": 1}]
    with pytest.raises(mt.NotVisible):
        mt.prep(r, "pat", "tom", since=None, today=TODAY)


def test_peers_and_people_above_cannot_open_a_person(r):
    for viewer, person in (("leo", "ana"), ("leo", "mia"), ("mia", "quinn"), ("quinn", "leo"), ("tom", "tom")):
        with pytest.raises(mt.NotVisible):
            mt.prep(r, viewer, person, since=None, today=TODAY)
    assert mt.prep(FakeReader(company_viewers={"pat"}), "pat", "leo", since=None, today=TODAY)["user_id"] == "leo"


def test_prep_has_goals_wins_stuck_and_changes_since_last_time(r):
    out = mt.prep(r, "mia", "leo", since=TODAY.fromordinal(TODAY.toordinal() - 7), today=TODAY)
    assert [g["id"] for g in out["goals"]] == ["g-leo", "g-leo2"]
    assert out["goals"][0]["checkins"][0]["note"] == "parts late"
    assert out["wins"]["minutes_per_day"] == 12.0 and out["wins"]["value_per_year"] == 9000.0
    assert [t["title"] for t in out["wins"]["verified_tickets"]] == ["t-leo-fixed"]
    stuck = " ".join(s["reason"] for s in out["stuck"])
    assert "parts" in stuck and "overdue" in stuck.lower() and "off track" in stuck.lower()
    changed = " ".join(c["text"] for c in out["changes"])
    assert "parts late" in changed and "40" not in changed and "48 to 52" in changed
    assert "g-leo2" not in changed


def test_department_page_access_and_scope(r):
    with pytest.raises(mt.Forbidden):
        mt.department(r, "quinn", "d-maintenance", today=TODAY)                             # a peer
    with pytest.raises(mt.Forbidden):
        mt.department(r, "ana", "d-maintenance", today=TODAY)                               # no reports
    whole = mt.department(r, "plant", "d-maintenance", today=TODAY)
    assert {p["user_id"] for p in whole["people"]} == {"mia", "leo", "tom", "ana"}
    assert [g["id"] for g in whole["department_goals"]] == ["g-dept"]
    assert {p["id"] for p in whole["projects"]} >= {"pr-leo", "pr-ana"} and whole["open_work"]["overdue"] == 3
    lead = mt.department(r, "leo", "d-maintenance", today=TODAY)                            # manages part of it
    assert {p["user_id"] for p in lead["people"]} == {"tom"} and lead["goals"] == whole["goals"]
    with pytest.raises(mt.NotFound):
        mt.department(r, "plant", "d-nope", today=TODAY)


def test_company_wide_department_is_shown_to_a_plants_leadership_for_that_plant(r):
    wide = lambda key: NS(id=f"d-{key}", key=key, name=key, scope="company", plant_id=None, hidden=False)
    r.departments = lambda: [wide("maintenance")]
    real = r.position_of
    r.position_of = lambda u: NS(title="", level=None, plant_id="P2") if u == "tom" else real(u)
    seen = mt.department(r, "plant", "d-maintenance", today=TODAY)
    assert seen["whole"] and {p["user_id"] for p in seen["people"]} == {"mia", "leo", "ana"}       # tom is at P2
    with pytest.raises(mt.Forbidden):
        mt.department(r, "quinn", "d-maintenance", today=TODAY, plant_id="P1")


def test_plant_view_is_for_plant_leadership(r):
    out = mt.plant(r, "plant", "P1", today=TODAY)
    assert [d["name"] for d in out["departments"]] == ["Maintenance", "Plant Leadership", "Production", "Quality"]
    assert not any("user_id" in d for d in out["departments"])
    for viewer in ("mia", "pat"):
        with pytest.raises(mt.Forbidden):
            mt.plant(r, viewer, "P1", today=TODAY)
    with pytest.raises(mt.Forbidden):
        mt.plant(r, "plant", "P2", today=TODAY)                                             # another plant


def test_weekly_note_says_what_moved_without_ranking_anyone(r):
    subject, body = mt.weekly_note(r, "plant", today=TODAY, app_url="https://app.example")
    assert "2 goals off track" in subject
    assert "Leo" in body and "parts late" in body and "pr-leo" in body and "Tom: No check-in" in body
    assert "https://app.example/team" in body
    assert mt.weekly_note(r, "ana", today=TODAY, app_url="x") is None                       # nobody under me
