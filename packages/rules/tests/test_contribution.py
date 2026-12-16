"""The contribution record (brief 229): numbers traced to sources, context beside them, and no ranking. Synthetic."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

from rules import contribution as R

TODAY = date(2026, 12, 14)
Q4 = R.parse_period("2026-Q4", TODAY)


def project(pid, *, led=True, minutes=120.0, savings=300.0, done=date(2026, 11, 2), before=0, after=0, status="done"):
    return NS(id=pid, title=f"Project {pid}", status=status, completed_on=done, led=led, minutes_per_month=minutes,
              savings_per_month=savings, repeat_before=before, repeat_after=after)


def ticket(n, kind="work_order", *, status="done", closed=date(2026, 10, 20), due=None, labels=(), reason="fixed",
           line="l1"):
    return NS(id=f"t{n}", number=1000 + n, title=f"Ticket {n}", kind=kind, status=status, labels=list(labels),
              due_on=due, close_reason=reason, line_id=line, closed_on=closed if status == "done" else None)


def goal(gid, *, due, value, target=40.0, agreement="accepted", checkins=()):
    return NS(id=gid, title=f"Goal {gid}", due=due, start_on=date(2026, 10, 5), cadence="weekly",
              agreement=agreement, direction="down", target=target, value=value, checkins=list(checkins))


def crew(skill, person, *, mine=False, shift="day", level=3):
    return NS(line_id="l1", line="Filler 1", skill_key=skill, skill=skill.title(), person_key=person, shift=shift,
              mine=mine, level=level, confirmed_on=date(2026, 5, 1))


def facts(**over):
    base = dict(projects=[], tickets=[], ideas=[], eng_changes=[], ppap=[], fixes=[], crew=[], goals=[],
                today=TODAY, owned_line_ids=["l1"], runs=[], stops=[], quality={},
                lines={"l1": NS(name="Filler 1", plant_id="p1"), "l2": NS(name="Packer 2", plant_id="p1")})
    return NS(**{**base, **over})


PERSON = {"id": "u1", "name": "Alex Gray", "title": "Technician", "department": "Maintenance",
          "department_key": "maintenance", "manager": "Morgan Diaz"}


def metrics(rec):
    return {m["key"]: m for m in rec["metrics"]}


def test_only_projects_they_led_count_into_their_verified_totals():
    rec = R.build(PERSON, facts(projects=[project("a"), project("b", minutes=60, savings=None),
                                          project("c", led=False, minutes=900),
                                          project("old", done=date(2026, 3, 1))]), Q4)
    m = metrics(rec)
    assert m["verified_minutes"]["value"] == 180
    assert [s["href"] for s in m["verified_minutes"]["sources"]] == ["/projects/a", "/projects/b"]
    assert m["verified_savings"]["value"] == 300 and len(m["verified_savings"]["sources"]) == 1
    assert m["projects_helped"]["value"] == 1
    assert [w["role"] for w in rec["top_wins"]] == ["led", "led", "helped"]


def test_a_finished_project_with_no_verified_result_adds_no_minutes():
    m = metrics(R.build(PERSON, facts(projects=[project("a", minutes=None, savings=None)]), Q4))
    assert m["verified_minutes"]["value"] == 0 and m["verified_savings"]["value"] is None
    assert m["verified_savings"]["display"] == "no data yet"
    assert m["projects_led"]["value"] == 1


def test_repeat_fault_is_eliminated_only_when_none_repeat_after():
    m = metrics(R.build(PERSON, facts(projects=[project("a", before=3), project("b", before=3, after=1)]), Q4))
    assert m["repeat_faults_eliminated"]["value"] == 1


def test_goals_met_missed_open_and_check_ins():
    goals = [goal("met", due=date(2026, 11, 30), value=30, checkins=[date(2026, 10, 5), date(2026, 10, 12)]),
             goal("missed", due=date(2026, 11, 30), value=50),
             goal("blank", due=date(2026, 11, 30), value=None),
             goal("open", due=date(2026, 12, 31), value=55),
             goal("unagreed", due=date(2026, 12, 31), value=1, agreement="proposed")]
    m = metrics(R.build(PERSON, facts(goals=goals), Q4))
    assert (m["goals_agreed"]["value"], m["goals_met"]["value"], m["goals_missed"]["value"],
            m["goals_open"]["value"], m["goals_no_data"]["value"]) == (4, 1, 1, 1, 1)
    assert m["checkins_kept"]["value"] == 2
    assert m["checkins_kept"]["display"].startswith("2 of ")


def test_work_pm_on_time_and_duplicates():
    tickets = [ticket(1), ticket(2, reason="duplicate"),
               ticket(3, labels=["PM"], due=date(2026, 10, 25)),
               ticket(4, labels=["PM"], due=date(2026, 10, 10), closed=date(2026, 10, 20)),
               ticket(5, labels=["PM"], due=date(2026, 11, 1), status="todo"),
               ticket(6, "quality_hold")]
    m = metrics(R.build(PERSON, facts(tickets=tickets), Q4))
    assert m["tickets_work_order"]["value"] == 3
    assert m["pm_on_time"]["display"] == "1 of 3"
    assert m["holds_handled"]["value"] == 1


def test_only_cover_is_per_shift():
    rec = R.build(PERSON, facts(crew=[crew("capper", "me", mine=True), crew("capper", "x", shift="night"),
                                      crew("labeler", "me", mine=True), crew("labeler", "y")]), Q4)
    m = metrics(rec)
    assert m["skills_signed_off"]["value"] == 2
    assert [s["label"] for s in m["only_cover"]["sources"]] == ["Capper (Filler 1)"]


def test_every_counted_number_has_one_source_each_and_every_source_links():
    f = facts(projects=[project("a")], tickets=[ticket(1)], goals=[goal("g", due=date(2026, 12, 31), value=1)],
              ideas=[NS(ticket_id="i1", title="Idea", on=date(2026, 10, 2))],
              fixes=[NS(incident_id="in1", title="Jam", on=date(2026, 10, 3))],
              ppap=[NS(ticket_id="pp", title="PPAP", status="approved", on=date(2026, 10, 3))],
              eng_changes=[NS(href="/tickets/e", title="ECR", role="raised", on=date(2026, 10, 3))],
              crew=[crew("capper", "me", mine=True)])
    for m in R.build(PERSON, f, Q4)["metrics"]:
        assert all(s["href"].startswith("/") for s in m["sources"]), m["key"]
        if m["key"] not in ("verified_minutes", "verified_savings", "checkins_kept", "pm_on_time"):
            assert m["value"] == len(m["sources"]), m["key"]
        elif m["value"]:
            assert m["sources"], m["key"]


def _run(day, line, good):
    start = datetime(day.year, day.month, day.day, 6, tzinfo=timezone.utc)
    return NS(line_id=line, machine_id=None, shift="day", started_at=start, ended_at=start + timedelta(hours=8),
              good=good, scrap=0, ideal_cycle_seconds=1.0, source_file="synthetic.csv", source_row=1)


def test_context_shows_the_lines_difficulty_against_the_plant():
    day = date(2026, 9, 1)
    stop = NS(line_id="l1", machine_id=None, started_at=datetime(2026, 9, 1, 7, tzinfo=timezone.utc),
              ended_at=datetime(2026, 9, 1, 8, tzinfo=timezone.utc), planned=False, reason_code="J",
              reason_text="Jam", source_file="synthetic.csv", source_row=1)
    rec = R.build(PERSON, facts(runs=[_run(day, "l1", 10000), _run(day, "l2", 25000)], stops=[stop],
                                tickets=[ticket(1, status="todo")]), Q4)
    line = rec["context"]["lines"][0]
    assert line["baseline_oee"] < line["plant_oee"] and line["stop_rate"] > line["plant_stop_rate"]
    assert line["trust"] == "no live data"
    assert rec["context"]["workload"]["open_items"] == 1 and rec["context"]["workload"]["lines_owned"] == 1
    assert all("Filler 1" in m["context"] and "Open now" in m["context"] for m in rec["metrics"])


def test_no_score_no_rank_and_nothing_about_activity():
    rec = R.build(PERSON, facts(projects=[project("a")]), Q4)
    words = ("score", "rank", "percentile", "attendance", "hours_online", "login", "clicks")
    for key in [m["key"] for m in rec["metrics"]] + list(rec) + list(rec["charts"]):
        assert not any(w in key for w in words), key
    assert rec["footer"] == R.FOOTER


@pytest.mark.parametrize("params,sort", [([], "verified_minutes"), (["sort_by"], "name"), (["order"], "name"),
                                         ([], "-name"), (["top"], "name")])
def test_people_are_never_ordered_by_a_number(params, sort):
    with pytest.raises(R.SortNotAllowed):
        R.check_team_params(params, sort)


def test_order_is_by_name_or_department():
    people = [{"id": "2", "name": "zed", "department": "Controls"}, {"id": "1", "name": "Amy", "department": "Quality"}]
    assert [p["name"] for p in R.order_people(people, "name")] == ["Amy", "zed"]
    assert [p["name"] for p in R.order_people(people, "department")] == ["zed", "Amy"]


def test_who_may_view():
    def may(mode, viewer, person, **kw):
        base = dict(can_see=True, is_admin=False, in_chain=False, is_direct=False)
        return R.may_view(mode, viewer, person, **{**base, **kw})

    assert not may("off", "a", "a")
    assert may("direct_reports", "a", "a")
    assert not may("direct_reports", "boss", "a", in_chain=True, is_admin=True)
    assert may("direct_reports", "boss", "a", is_direct=True)
    assert may("chain", "boss", "a", in_chain=True) and may("chain", "admin", "a", is_admin=True)
    assert not may("chain", "ops", "a")                       # can_see alone is not enough
    assert not may("chain", "boss", "a", can_see=False, in_chain=True)


def test_periods():
    assert (Q4.start, Q4.end) == (date(2026, 10, 1), date(2026, 12, 31))
    assert R.parse_period("2026", TODAY).end == date(2026, 12, 31)
    assert R.parse_period(None, TODAY).key == "2026-Q4"
    with pytest.raises(R.BadPeriod):
        R.parse_period("2026-Q5", TODAY)
