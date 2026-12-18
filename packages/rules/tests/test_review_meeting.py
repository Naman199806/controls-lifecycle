"""The weekly review meeting (brief 241): agenda rules, carry-over of last week's actions, action to ticket, summary."""
from __future__ import annotations

from datetime import date

import pytest

from rules import review_meeting as M

TODAY = date(2026, 12, 14)


def facts(**kw):
    base = dict(last_actions=[], kpis=[], losses=[], projects=[], tickets=[], book=[])
    base.update(kw)
    return base


def kinds(items):
    return [i.kind for i in items]


def test_empty_week_has_no_items_and_lists_what_was_clear():
    a = M.build_agenda(facts(), today=TODAY)
    assert a.items == []
    assert set(a.quiet) == {"Last week's actions", "KPIs against goals", "Top losses", "Projects at risk",
                            "Overdue tickets", "Line book approvals"}


def test_agenda_order_is_fixed_and_each_item_cites_its_rule():
    a = M.build_agenda(facts(
        last_actions=[{"id": "a1", "text": "Swap sensor", "owner_name": "Ana", "due_on": date(2026, 12, 10), "ticket_status": None}],
        kpis=[{"key": "oee", "label": "OEE", "value": 71.0, "vs_last_points": -4.0, "target": 80.0}],
        losses=[{"key": "jam", "label": "Jam", "minutes": 90, "stops": 4}],
        projects=[{"id": "p1", "title": "Retrofit", "health": "at_risk", "owner": "Bo", "due_date": date(2026, 12, 30), "reason": "milestone late"}],
        tickets=[{"id": "t1", "number": "#1001", "title": "Fix guard", "owner": "Cy", "due_on": date(2026, 12, 1)}],
        book=[{"id": "b1", "ref": "CHG-1", "title": "New LOTO", "status": "in_review", "submitted_on": date(2026, 12, 8)}]), today=TODAY)
    assert kinds(a.items) == ["last_actions", "kpis", "losses", "projects", "tickets", "book"]
    assert all(i.rule for i in a.items) and a.quiet == []
    assert [i.position for i in a.items] == list(range(6))


def test_kpis_only_those_that_moved_and_the_three_biggest_moves():
    ks = [{"key": k, "label": k, "value": 70.0, "vs_last_points": v, "target": 80.0}
          for k, v in (("a", 0.2), ("b", -6.0), ("c", 3.0), ("d", -1.0), ("e", 9.0))]
    item = M.build_agenda(facts(kpis=ks), today=TODAY).items[0]
    assert [f["key"] for f in item.facts] == ["e", "b", "c"]
    assert item.facts[0]["gap_to_goal"] == pytest.approx(-10.0)


def test_kpi_without_a_previous_week_is_left_out():
    ks = [{"key": "oee", "label": "OEE", "value": 70.0, "vs_last_points": None, "target": None}]
    assert M.build_agenda(facts(kpis=ks), today=TODAY).items == []


def test_losses_are_the_top_three_by_minutes():
    ls = [{"key": str(i), "label": f"L{i}", "minutes": m, "stops": 1} for i, m in enumerate((10, 50, 30, 40))]
    item = M.build_agenda(facts(losses=ls), today=TODAY).items[0]
    assert [f["minutes"] for f in item.facts] == [50, 40, 30]


def test_projects_only_at_risk_or_off_track_worst_first():
    ps = [{"id": "1", "title": "ok", "health": "on_track", "owner": "x", "due_date": date(2027, 1, 1), "reason": ""},
          {"id": "2", "title": "risk", "health": "at_risk", "owner": "x", "due_date": date(2026, 12, 20), "reason": "r"},
          {"id": "3", "title": "off", "health": "off_track", "owner": "x", "due_date": date(2027, 2, 1), "reason": "r"}]
    item = M.build_agenda(facts(projects=ps), today=TODAY).items[0]
    assert [f["title"] for f in item.facts] == ["off", "risk"]


def test_tickets_need_to_be_more_than_seven_days_overdue():
    ts = [{"id": "a", "number": "#1", "title": "7 days", "owner": "x", "due_on": date(2026, 12, 7)},
          {"id": "b", "number": "#2", "title": "8 days", "owner": "x", "due_on": date(2026, 12, 6)},
          {"id": "c", "number": "#3", "title": "30 days", "owner": "x", "due_on": date(2026, 11, 14)},
          {"id": "d", "number": "#4", "title": "no due", "owner": "x", "due_on": None}]
    item = M.build_agenda(facts(tickets=ts), today=TODAY).items[0]
    assert [f["number"] for f in item.facts] == ["#3", "#2"]
    assert item.facts[0]["days_overdue"] == 30


def test_book_lists_only_open_approvals_oldest_first():
    bs = [{"id": "1", "ref": "A", "title": "t", "status": "published", "submitted_on": date(2026, 12, 1)},
          {"id": "2", "ref": "B", "title": "t", "status": "in_review", "submitted_on": date(2026, 12, 9)},
          {"id": "3", "ref": "C", "title": "t", "status": "in_review", "submitted_on": date(2026, 12, 2)}]
    item = M.build_agenda(facts(book=bs), today=TODAY).items[0]
    assert [f["ref"] for f in item.facts] == ["C", "B"]
    assert item.facts[0]["waiting_days"] == 12


def test_planned_time_per_item():
    a = M.build_agenda(facts(losses=[{"key": "j", "label": "J", "minutes": 5, "stops": 1}],
                             book=[{"id": "1", "ref": "A", "title": "t", "status": "in_review", "submitted_on": TODAY}]), today=TODAY)
    assert [i.planned_seconds for i in a.items] == [M.PLANNED["losses"], M.PLANNED["book"]]
    assert M.total_seconds(a.items) == M.PLANNED["losses"] + M.PLANNED["book"]


# ---- carry-over ---------------------------------------------------------------------------------------------

def act(**kw):
    base = dict(id="x", text="Do it", owner_name="Ana", due_on=date(2026, 12, 10), ticket_status=None, outcome="open")
    base.update(kw)
    return base


def test_action_state_follows_ticket_and_due_date():
    assert M.action_state(act(ticket_status="done"), TODAY) == "done"
    assert M.action_state(act(ticket_status="verified"), TODAY) == "done"
    assert M.action_state(act(ticket_status="in_progress"), TODAY) == "late"      # due 12-10, today 12-14
    assert M.action_state(act(due_on=date(2026, 12, 20)), TODAY) == "open"
    assert M.action_state(act(due_on=None), TODAY) == "open"
    assert M.action_state(act(outcome="dropped"), TODAY) == "dropped"


def test_carry_over_opens_with_unfinished_actions_and_marks_each():
    got = M.carry_over([act(id="1", ticket_status="done"), act(id="2"), act(id="3", outcome="dropped"),
                        act(id="4", due_on=date(2026, 12, 18))], TODAY)
    assert [(g["id"], g["state"]) for g in got] == [("1", "done"), ("2", "late"), ("4", "open")]


def test_close_action_needs_a_reason_to_drop_or_to_call_late():
    with pytest.raises(M.MeetingError) as e:
        M.check_outcome("dropped", "  ")
    assert e.value.code == M.REASON_REQUIRED
    with pytest.raises(M.MeetingError):
        M.check_outcome("late", "")
    assert M.check_outcome("done", "") == ""
    assert M.check_outcome("dropped", " Line retired ") == "Line retired"
    with pytest.raises(M.MeetingError) as e:
        M.check_outcome("open", "x")
    assert e.value.code == M.OUTCOME_UNKNOWN


# ---- actions ------------------------------------------------------------------------------------------------

def test_action_needs_owner_text_and_valid_due_date():
    M.check_action("action", "Replace sensor", owner=("u1", "Ana"), due_on=date(2026, 12, 20), today=TODAY)
    with pytest.raises(M.MeetingError) as e:
        M.check_action("action", "Replace sensor", owner=None, due_on=None, today=TODAY)
    assert e.value.code == M.OWNER_REQUIRED
    with pytest.raises(M.MeetingError) as e:
        M.check_action("action", " ", owner=("u1", "Ana"), due_on=None, today=TODAY)
    assert e.value.code == M.TEXT_REQUIRED
    with pytest.raises(M.MeetingError) as e:
        M.check_action("action", "x", owner=("u1", "Ana"), due_on=date(2026, 12, 1), today=TODAY)
    assert e.value.code == M.DUE_IN_PAST
    M.check_action("decision", "We keep the old guard", owner=None, due_on=None, today=TODAY)


def test_ticket_for_action_has_owner_due_and_a_link_back():
    t = M.ticket_for_action({"scope_kind": "line", "scope_ref": "L1", "scope_name": "Line 1", "week_start": date(2026, 12, 7), "id": "m1"},
                            {"text": "Replace sensor", "owner_name": "Ana", "due_on": date(2026, 12, 20)}, item_title="Top losses")
    assert t["kind"] == "follow_up" and t["due_on"] == date(2026, 12, 20)
    assert t["title"] == "Replace sensor"
    assert "Line 1" in t["description"] and "Top losses" in t["description"]
    assert t["source"]["href"] == "/lines/L1/review?week=2026-12-07&meeting=1"


# ---- order and summary --------------------------------------------------------------------------------------

def test_reorder_keeps_unknown_out_and_missing_at_the_end():
    assert M.reorder(["a", "b", "c"], ["c", "zzz", "a"]) == ["c", "a", "b"]


def test_summary_is_one_page_and_has_what_was_decided():
    s = M.summary({"scope_name": "Line 1", "week_start": date(2026, 12, 7), "attendees": [{"name": "Ana"}, {"name": "Bo"}]},
                  items=[{"title": "Top losses", "notes": "Jams on infeed", "spent_seconds": 190, "planned_seconds": 180, "hidden": False},
                         {"title": "Hidden one", "notes": "x", "spent_seconds": 0, "planned_seconds": 120, "hidden": True}],
                  actions=[{"kind": "decision", "text": "Keep the guard", "owner_name": "", "due_on": None},
                           {"kind": "action", "text": "Replace sensor", "owner_name": "Ana", "due_on": date(2026, 12, 20), "ticket_number": "#1007"}],
                  carried=[{"text": "Old one", "state": "late", "owner_name": "Bo"}])
    assert s["title"] == "Weekly review: Line 1, week of 2026-12-07"
    assert s["attendees"] == ["Ana", "Bo"]
    assert [i["title"] for i in s["items"]] == ["Top losses"]
    assert s["items"][0]["over_time"] is True
    assert s["decisions"] == ["Keep the guard"]
    assert s["actions"][0]["ticket_number"] == "#1007"
    assert s["carried"][0]["state"] == "late"
    assert "Replace sensor" in s["text"] and "Ana" in s["text"] and "Keep the guard" in s["text"]
    assert len(s["text"]) < 4000
