"""Brief 233: the line card, "needs me most", and the weekly owner summary. Synthetic data."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N

from rules import my_lines as R

NOW = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)          # a Wednesday
TODAY = NOW.date()


def stop(days_ago: int, minutes: float, *, machine="m1", reason="Jam", planned=False):
    start = datetime.combine(TODAY - timedelta(days=days_ago), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=8)
    return N(line_id="l1", machine_id=machine, started_at=start, ended_at=start + timedelta(minutes=minutes),
             planned=planned, reason_code=None, reason_text=reason, oee_loss=None)


def facts(line_id="l1", name="Filler 1", **kw):
    base = dict(line_id=line_id, name=name, plant_id="p1", plant_name="Akron", owner_id="u1", owner_name="Casey Lund",
                department="Production", events=[], data_days=set(), ever=False, connected=False, machines={"m1": "Filler"},
                first_machine="m1", oee=None, oee_goal=None, stops_waiting=0, tickets=[], projects=[], changes=[], dq=None)
    base.update(kw)
    return N(**base)


def ticket(n=1001, due=-2, status="todo"):
    return N(id=f"t{n}", number=n, title="Fix guard", status=status, due_on=TODAY + timedelta(days=due))


def project(health=None, due=30, status="in_progress"):
    return N(id="pr1", title="Cut changeover", status=status, due_date=TODAY + timedelta(days=due), health=health,
             health_note="waiting on parts", health_at=NOW)


def test_owner_without_data_is_told_what_to_connect_and_gets_no_numbers():
    c = R.card(facts(), NOW)
    assert c["has_data"] is False
    assert c["connect"]["href"] == "/lines/l1/data" and "Connect" in c["connect"]["message"]
    assert c["downtime"] is None and c["oee"] is None and c["biggest_loss"] is None


def test_downtime_today_and_week_against_normal():
    events = [stop(0, 90), stop(1, 30)] + [stop(d, 20) for d in range(3, 13)]           # 10 earlier days of 20 min
    days = {TODAY - timedelta(days=d) for d in [0, 1, 2, *range(3, 13)]}
    c = R.card(facts(events=events, data_days=days, ever=True), NOW)
    d = c["downtime"]
    assert d["today"] == 90 and d["week"] == 120
    assert d["normal_day"] == 20 and d["week_normal"] == 60                             # 3 data days this week
    assert d["today_over"] and d["week_over"]


def test_a_day_without_data_is_not_zero_and_a_short_history_has_no_normal():
    c = R.card(facts(events=[stop(1, 30)], data_days={TODAY - timedelta(days=1)}, ever=True), NOW)
    d = c["downtime"]
    assert d["today"] is None and d["week"] == 30 and d["normal_day"] is None and not d["week_over"]


def test_biggest_loss_is_the_machine_and_reason_with_most_unplanned_minutes_this_week():
    events = [stop(0, 10), stop(1, 25, reason="Motor"), stop(1, 200, reason="CIP", planned=True)]
    c = R.card(facts(events=events, data_days={TODAY}, ever=True), NOW)
    assert c["biggest_loss"] == {"label": "Motor", "machine_id": "m1", "machine_name": "Filler", "minutes": 25.0}


def test_oee_against_goal_and_work_waiting():
    c = R.card(facts(ever=True, oee=61.0, oee_goal=75.0, stops_waiting=3, tickets=[ticket(), ticket(1002, due=1), ticket(1003, status="done")],
                     projects=[project("at_risk"), project()], changes=[{"id": "c1", "ref": "BC-1", "title": "New torque"}]), NOW)
    assert c["oee"] == {"value": 61.0, "goal": 75.0, "below": True}
    assert c["overdue_tickets"]["count"] == 1 and c["projects_at_risk"]["count"] == 1
    assert c["changes_waiting"]["items"][0]["href"] == "/book/changes/c1"
    # 5 per change + 3 per overdue ticket + 3 per project at risk + 4 OEE below goal + 1 per stop
    assert c["score"] == 5 + 3 + 3 + 4 + 3
    assert any("line book change" in w for w in c["why"])


def test_no_oee_value_says_no_data_and_keeps_the_goal():
    c = R.card(facts(ever=True, oee_goal=75.0), NOW)
    assert c["oee"] == {"value": None, "goal": 75.0, "below": False}


def test_stop_points_are_capped_and_untrusted_data_counts():
    c = R.card(facts(ever=True, stops_waiting=40), NOW)
    assert c["score"] == R.STOPS_CAP


def test_needs_me_most_orders_by_points_then_name():
    cards = [R.card(facts("a", "Beta"), NOW), R.card(facts("b", "Alpha"), NOW),
             R.card(facts("c", "Zed", ever=True, tickets=[ticket()]), NOW)]
    assert [c["name"] for c in R.rank(cards)] == ["Zed", "Alpha", "Beta"]
    assert "points" in R.RULE.lower()


def test_trust_is_unknown_without_a_live_connection():
    c = R.card(facts(ever=True), NOW)
    assert c["trust"]["status"] == "not_enough_data" and c["trust"]["reasons"]


def test_wins_are_only_this_weeks_verified_work():
    monday = TODAY - timedelta(days=TODAY.weekday())
    done = [N(id="p1", title="Faster CIP", completed_on=monday, result=("improved", 12.0), actual_cost=None),
            N(id="p2", title="Old", completed_on=monday - timedelta(days=1), result=("improved", 9.0), actual_cost=None),
            N(id="p3", title="No change", completed_on=TODAY, result=("no_change", 0.0), actual_cost=None)]
    ver = [N(id="t1", number=1001, title="Guard", status="verified", verified_on=TODAY),
           N(id="t2", number=1002, title="x", status="verified", verified_on=monday - timedelta(days=3)),
           N(id="t3", number=1003, title="open", status="todo", verified_on=TODAY)]
    w = R.wins(done, ver, today=TODAY, facts=lambda result, cost, rate: (*result, None))
    assert [x["title"] for x in w] == ["Faster CIP", "Ticket #1001 Guard"]
    assert w[0]["minutes_per_day"] == 12.0


def test_weekly_summary_has_the_card_items_in_order_or_nothing():
    assert R.summary([], app_url="https://app") is None
    cards = R.rank([R.card(facts(), NOW), R.card(facts("c", "Zed", ever=True, tickets=[ticket()], stops_waiting=2), NOW)])
    subject, body = R.summary(cards, app_url="https://app/")
    assert subject == "Your lines this week: 2"
    assert body.index("Zed") < body.index("Filler 1")
    assert "Overdue tickets: 1" in body and "Stops waiting for a reason: 2" in body
    assert "Connect" in body and body.rstrip().endswith("https://app/my-lines")
