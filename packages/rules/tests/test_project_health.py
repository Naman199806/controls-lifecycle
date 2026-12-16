"""Project health, the weekly draft and close-out (brief 238). Pure rules, synthetic facts."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from rules import project_health as H

TODAY = date(2026, 12, 16)
VECTORS = Path(__file__).resolve().parents[3] / "apps" / "web" / "features" / "project-health" / "vectors.json"


def day(n: int) -> date:
    return TODAY + timedelta(days=n)


def run(**kw):
    base = dict(status="in_progress", start=day(-30), due=day(60), milestones=[], tickets=[], kpi=None,
                last_update=day(-2))
    base.update(kw)
    return H.assess(today=TODAY, **base)


def ms(mid="m1", due=10, done=None):
    return H.MilestoneFact(mid, "Trial starts", day(due), None if done is None else day(done))


def tk(**kw):
    base = dict(number=1042, milestone_id="m1", status="todo", item_status="todo", due_on=None)
    base.update(kw)
    return H.TicketFact(**base)


def test_nothing_wrong_is_on_track_with_a_written_reason():
    h = run(milestones=[ms()])
    assert h.health == "on_track" and "no milestone is late" in h.reason.lower()


def test_only_planned_and_running_projects_are_judged():
    for status in ("idea", "done", "dropped"):
        assert run(status=status).health is None


def test_due_date_passed_is_off_track():
    h = run(due=day(-3))
    assert h.health == "off_track" and "3 days" in h.reason


def test_milestone_overdue():
    assert run(milestones=[ms(due=-1)]).health == "at_risk"
    assert run(milestones=[ms(due=-14)]).health == "off_track"
    assert run(milestones=[ms(due=-20, done=-21)]).health == "on_track"


def test_blocking_tickets():
    waiting = run(milestones=[ms()], tickets=[tk(status="waiting")])
    assert waiting.health == "at_risk" and "#1042" in waiting.reason
    assert run(milestones=[ms()], tickets=[tk(item_status="blocked")]).health == "at_risk"
    assert run(milestones=[ms()], tickets=[tk(due_on=day(11))]).health == "at_risk"       # due after the milestone
    assert run(milestones=[ms(due=-2)], tickets=[tk(status="waiting")]).health == "off_track"
    for harmless in (tk(status="done", item_status="blocked"), tk(), tk(status="waiting", milestone_id=None)):
        assert run(milestones=[ms()], tickets=[harmless]).health == "on_track"


def test_kpi_trend_against_goal():
    def kpi(values):
        return H.KpiFact("OEE", baseline=60, target=70, due=day(28),
                         points=tuple((day(-7 * (len(values) - i)), v) for i, v in enumerate(values)))
    assert run(kpi=kpi([60, 63, 66])).health == "on_track"
    assert run(kpi=kpi([60, 61, 62])).health == "at_risk"
    off = run(kpi=kpi([60, 59, 58]))
    assert off.health == "off_track" and "OEE" in off.reason
    assert run(kpi=H.KpiFact("OEE", 60, 70, day(28), ())).health == "on_track"       # no data is not a verdict


def test_days_since_last_update():
    assert run(last_update=day(-13)).health == "on_track"
    assert run(last_update=day(-14)).health == "at_risk"
    assert run(last_update=day(-35)).health == "off_track"
    assert run(status="planned", last_update=day(-60)).health == "on_track"


def test_worst_reason_comes_first():
    h = run(milestones=[ms(due=-1)], last_update=day(-40))
    assert h.health == "off_track" and h.reasons[0].level == "off_track" and len(h.reasons) == 2


def test_close_needs_a_verified_result_or_a_reason():
    downtime = {"downtime": {"status": "ok", "recovered_minutes_per_month": 120.0, "dollars_per_month": 900.0,
                             "cost": {"basis": "plant"}}}
    assert H.verified_result(downtime) == {"minutes_per_month": 120.0, "savings_per_month": 900.0, "basis": "downtime"}
    benchmark = {"downtime": {**downtime["downtime"], "cost": {"basis": "benchmark"}}}
    assert H.verified_result(benchmark)["savings_per_month"] is None
    assert H.verified_result({"label": "improved"})["basis"] == "kpi"
    for nothing in (None, {"label": "no_change"}, {"label": "not_enough_data"}):
        assert H.verified_result(nothing) is None
        assert H.close_problem(nothing, None) and H.close_problem(nothing, "  ") and H.close_problem(nothing, "n/a")
        assert H.close_problem(nothing, "Guard fixture was a safety fix, no minutes to measure") is None
    assert H.close_problem(downtime, None) is None


def test_weekly_draft_is_a_template_filled_with_facts():
    text = H.draft_update(
        health=run(milestones=[ms(due=-1)]), week_start=date(2026, 12, 7),
        closed=["#1040 Order parts"], milestones_done=["Design approved"],
        kpi=("OEE", 61.0, 63.5, "%"), next_milestone=("Go live", day(12)))
    assert text.splitlines() == [
        "Week of 2026-12-07: at risk. " + run(milestones=[ms(due=-1)]).reason,
        "Closed: #1040 Order parts.",
        "Milestones reached: Design approved.",
        "OEE: 61% to 63.5%.",
        "Next milestone: Go live, 2026-12-28.",
    ]
    quiet = H.draft_update(health=run(), week_start=date(2026, 12, 7), closed=[], milestones_done=[], kpi=None,
                           next_milestone=None)
    assert "Closed: nothing." in quiet and "KPI: no data yet." in quiet and "Next milestone: none set." in quiet
    assert len(H.draft_update(health=run(), week_start=TODAY, closed=["x" * 200] * 40, milestones_done=[], kpi=None,
                              next_milestone=None)) <= 2000


def test_shared_vectors_with_the_web_mirror():
    for v in json.loads(VECTORS.read_text(encoding="utf-8")):
        i = v["in"]
        d = lambda x: None if x is None else date.fromisoformat(x)
        got = H.assess(
            status=i["status"], start=d(i["start"]), due=d(i["due"]), today=d(i["today"]),
            last_update=d(i["last_update"]), kpi=None,
            milestones=[H.MilestoneFact(m["id"], m["title"], d(m["due"]), d(m["done_on"])) for m in i["milestones"]],
            tickets=[H.TicketFact(t["number"], t["milestone_id"], t["status"], t["item_status"], d(t["due_on"]))
                     for t in i["tickets"]])
        assert (got.health, got.reason) == (v["health"], v["reason"]), v["name"]
