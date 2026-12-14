"""Project board (brief 201) against a real Postgres with RLS: items, views, board config, status posts."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import text

from store import StoreNotFound, lines, machines, plants
from store import project_board as pb
from store import projects as pj
from store import tickets as tk
from store.errors import StoreInvalidInput


@pytest.fixture
def world(a, tenants):
    with a() as s:
        plant = plants.create(s, "Board plant")
        ln = lines.create(s, plant.id, f"Filler {uuid.uuid4().hex[:6]}")
        m = machines.create(s, ln.id, "Capper")
        p = pj.create(s, ln.id, title="Annual shutdown", kind="retrofit", owner_name="Erin Walsh")
        ms = pj.add_milestone(s, p.id, "Lockout", date(2027, 1, 5))
    return {"plant": plant.id, "line": ln.id, "machine": m.id, "project": p.id, "ms": ms, "user": tenants[0].user_id}


def _ticket(s, world, title="Replace guard"):
    me = (world["user"], "Erin Walsh")
    return tk.create(s, world["plant"], title=title, by=me, owner=me, line_id=world["line"], machine_id=world["machine"],
                     due_on=date(2027, 1, 9))


def test_default_board_and_set_board(a, world):
    with a() as s:
        board = pb.get_board(s, world["project"])
        assert [x["key"] for x in board["statuses"]] == ["todo", "doing", "done"] and board["scope"] == "line"
        new = pb.set_board(s, world["project"], {
            "statuses": [{"key": "plan", "label": "Plan", "wip": 3, "done": False}, {"key": "end", "label": "Done", "done": True}],
            "fields": [{"id": "vendor", "name": "Vendor", "type": "text"}, {"id": "size", "name": "Size", "type": "select", "options": ["S", "L"]}],
            "template": "shutdown", "scope": "plant", "line_ids": [str(world["line"])],
            "windows": [{"start": "2027-01-04", "end": "2027-01-10", "label": "Shutdown"}]}, goal="Done by the 10th")
        assert new["statuses"][0]["wip"] == 3 and pb.get_board(s, world["project"])["template"] == "shutdown"
        assert pb.get_goal(s, world["project"]) == "Done by the 10th"


def test_board_validation(a, world):
    bad = [{"statuses": []}, {"statuses": [{"key": "a", "label": "A", "done": False}]},
           {"statuses": [{"key": "a", "label": "A", "done": True}, {"key": "a", "label": "B"}]},
           {"statuses": [{"key": "a", "label": "A", "done": True, "wip": 0}]},
           {"fields": [{"id": "x", "name": "X", "type": "emoji"}]},
           {"fields": [{"id": "x", "name": "X", "type": "select", "options": []}]},
           {"scope": "galaxy"}, {"windows": [{"start": "2027-02-02", "end": "2027-02-01"}]}]
    with a() as s:
        for b in bad:
            with pytest.raises(StoreInvalidInput):
                pb.set_board(s, world["project"], b)


def test_items_draft_ticket_move_and_totals(a, world):
    with a() as s:
        d1 = pb.add_item(s, world["project"], title="Order servo", estimate_h=4, cost=1200, due_on=date(2027, 1, 3))
        d2 = pb.add_item(s, world["project"], title="Book crane", status="doing")
        assert d1.status == "todo" and d2.status == "doing" and d1.position < 100
        t = _ticket(s, world)
        it = pb.add_item(s, world["project"], title="", ticket_id=t["id"])
        assert it.ticket_id == t["id"] and it.title == "Replace guard" and it.due_on == date(2027, 1, 9)
        assert pb.items_for_ticket(s, t["id"])[0][2:] == ("todo", "To do")
        with pytest.raises(StoreInvalidInput):                         # the same ticket twice
            pb.add_item(s, world["project"], title="", ticket_id=t["id"])
        assert pb.add_tickets(s, world["project"], [t["id"]]) == []   # bulk skips what is already there
        moved = pb.move_item(s, it.id, "doing", before_id=d2.id)
        order = [i.id for i in pb.list_items(s, world["project"]) if i.status == "doing"]
        assert moved.status == "doing" and order == [it.id, d2.id]
        with pytest.raises(StoreInvalidInput):
            pb.move_item(s, it.id, "nowhere")
        assert pb.delete_item(s, it.id) and pb.items_for_ticket(s, t["id"]) == []
        with pytest.raises(StoreNotFound):
            pb.get_item(s, it.id)


def test_item_update_and_custom_fields(a, world):
    with a() as s:
        pb.set_board(s, world["project"], {"fields": [
            {"id": "vendor", "name": "Vendor", "type": "text"}, {"id": "cost2", "name": "Quote", "type": "cost"},
            {"id": "size", "name": "Size", "type": "select", "options": ["S", "L"]}, {"id": "due2", "name": "Ship", "type": "date"}],
            "statuses": pb.DEFAULT_STATUSES})
        i = pb.add_item(s, world["project"], title="Servo")
        u = pb.update_item(s, i.id, custom={"vendor": "Acme", "cost2": 900, "size": "L", "due2": "2027-01-02"},
                           start_on=date(2027, 1, 1), due_on=date(2027, 1, 4), estimate_h=2)
        assert u.custom == {"vendor": "Acme", "cost2": 900.0, "size": "L", "due2": "2027-01-02"} and u.estimate_h == 2
        for bad in (dict(custom={"nope": 1}), dict(custom={"size": "XL"}), dict(due_on=date(2026, 12, 1)),
                    dict(cost=-1), dict(priority="asap"), dict(title=" ")):
            with pytest.raises(StoreInvalidInput):
                pb.update_item(s, i.id, **bad)
        assert pb.update_item(s, i.id, custom={"vendor": ""}).custom.get("vendor") is None
        with pytest.raises(StoreInvalidInput):                           # a status that still holds items cannot go
            pb.set_board(s, world["project"], {"statuses": [{"key": "end", "label": "End", "done": True}]})


def test_milestone_must_belong(a, world):
    with a() as s:
        other = pj.create(s, world["line"], title="Other", kind="npi", owner_name="E")
        foreign = pj.add_milestone(s, other.id, "x", date(2027, 2, 1))
        with pytest.raises(StoreInvalidInput):
            pb.add_item(s, world["project"], title="x", milestone_id=foreign.id)


def test_views_and_posts(a, world):
    with a() as s:
        v = pb.create_view(s, world["project"], name="By owner", layout="board", config={"board_by": "owner"})
        pb.create_view(s, world["project"], name="Plan", layout="timeline")
        assert [x.name for x in pb.list_views(s, world["project"])] == ["By owner", "Plan"]
        assert pb.update_view(s, v.id, name="By team", config={"board_by": "team"}).config == {"board_by": "team"}
        with pytest.raises(StoreInvalidInput):
            pb.create_view(s, world["project"], name="x", layout="gantt")
        assert pb.delete_view(s, v.id) and not pb.delete_view(s, v.id)
        p1 = pb.add_post(s, world["project"], health="on_track", note="Parts ordered", author_name="Erin")
        p2 = pb.add_post(s, world["project"], health="at_risk", note="Crane late", author_name="Erin")
        assert [p.id for p in pb.list_posts(s, world["project"])] == [p2.id, p1.id]
        with pytest.raises(StoreInvalidInput):
            pb.add_post(s, world["project"], health="great", note="", author_name="Erin")


def test_other_tenant_sees_nothing(a, b, world):
    with a() as s:
        i = pb.add_item(s, world["project"], title="Secret")
        v = pb.create_view(s, world["project"], name="V", layout="table")
    with b() as s:
        with pytest.raises(StoreNotFound):
            pb.get_item(s, i.id)
        with pytest.raises(StoreNotFound):
            pb.list_items(s, world["project"])
        with pytest.raises(StoreNotFound):
            pb.get_view(s, v.id)
        assert pb.list_views(s, world["project"]) == []
