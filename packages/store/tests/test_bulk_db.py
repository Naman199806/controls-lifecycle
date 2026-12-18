"""store.bulk against a real Postgres with RLS (brief 261): bulk edit with preview and undo, copy line to line, paste import.
Skipped without a database."""
from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text

from store import bulk, lines, loss_tree, machines, plants
from store import line_book as lb
from store import pm_plans as pm
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


def world(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Bulk plant {tag}")
    l1, l2 = lines.create(s, p.id, "Line 1"), lines.create(s, p.id, "Line 2")
    return p, l1, l2


def task(s, m, title, days=30, **kw):
    return pm.create_task(s, pm.TaskIn(machine_id=m.id, title=title, source="person", kind=kw.pop("kind", "inspection"), interval_days=days, **kw))


def by(s):
    return (s.user_id, "Erin")


def test_pm_bulk_edit_preview_writes_nothing_then_apply_and_undo(a):
    with a() as s:
        p, l1, l2 = world(s)
        m = machines.create(s, l1.id, "Capper")
        other = machines.create(s, l2.id, "Elsewhere")
        t1, t2, t3 = task(s, m, "Lubricate", 30), task(s, m, "Check belt", 7), task(s, other, "Other line", 7)
        retired = task(s, m, "Old", 7)
        pm.retire_task(s, retired.id, reason="gone")
        ids = [t1.id, t2.id, t3.id, retired.id]
        pv = bulk.plan(s, "pm_task", l1.id, ids, {"interval_days": 14})
        assert pv["summary"] == {"will_change": 2, "already": 0, "skipped": 2}
        assert {x["id"] for x in pv["missing"]} == {str(t3.id)}
        assert pm.get_task(s, t1.id).interval_days == 30                       # the preview stored nothing
        res = bulk.apply(s, by(s), "pm_task", l1.id, ids, {"interval_days": 14})
        assert res["changed"] == 2 and len(res["skipped"]) == 2 and res["batch_id"]
        assert pm.get_task(s, t1.id).interval_days == 14 and pm.get_task(s, t3.id).interval_days == 7
        assert pm.get_task(s, retired.id).interval_days == 7
        # somebody changes one of them afterwards: undo leaves it alone and says so
        bulk._write(s, "pm_task", t2.id, {"interval_days": 99})
        back = bulk.undo(s, res["batch_id"])
        assert back["changed"] == 1 and len(back["skipped"]) == 1 and "changed since" in back["skipped"][0]["message"]
        assert pm.get_task(s, t1.id).interval_days == 30 and pm.get_task(s, t2.id).interval_days == 99
        with pytest.raises(StoreInvalidTransition):
            bulk.undo(s, res["batch_id"])                                      # once


def test_pm_owner_set_clear_and_read(a):
    with a() as s:
        p, l1, _ = world(s)
        m = machines.create(s, l1.id, "Capper")
        t = task(s, m, "Lubricate")
        who = (str(s.user_id), "Maria Gomez")
        res = bulk.apply(s, by(s), "pm_task", l1.id, [t.id], {"owner": who})
        assert res["changed"] == 1 and bulk.pm_owners(s, l1.id) == {str(t.id): {"user_id": str(s.user_id), "name": "Maria Gomez"}}
        assert bulk.apply(s, by(s), "pm_task", l1.id, [t.id], {"owner": who})["changed"] == 0     # already that way
        bulk.undo(s, res["batch_id"])
        assert bulk.pm_owners(s, l1.id) == {}


def test_a_blocked_field_is_left_out_and_listed(a):
    with a() as s:
        p, l1, _ = world(s)
        m = machines.create(s, l1.id, "Capper")
        t = task(s, m, "Lubricate", 30)
        res = bulk.apply(s, by(s), "pm_task", l1.id, [t.id], {"interval_days": 10, "owner": (str(s.user_id), "Maria")}, blocked={"owner": "no"})
        assert res["rows"][0]["after"] == {"interval_days": 10} and res["blocked"] == {"owner": "no"}
        assert bulk.pm_owners(s, l1.id) == {}


def test_machine_criticality_and_validation(a):
    with a() as s:
        p, l1, _ = world(s)
        ms = [machines.create(s, l1.id, f"M{i}", criticality=2) for i in range(3)]
        res = bulk.apply(s, by(s), "machine", l1.id, [m.id for m in ms], {"criticality": 5})
        assert res["changed"] == 3 and all(machines.get(s, m.id).criticality == 5 for m in ms)
        bulk.undo(s, res["batch_id"])
        assert all(machines.get(s, m.id).criticality == 2 for m in ms)
        for bad in ({"criticality": 9}, {}, {"name": "x"}):
            with pytest.raises(StoreInvalidInput):
                bulk.plan(s, "machine", l1.id, [ms[0].id], bad)
        with pytest.raises(StoreInvalidInput):
            bulk.plan(s, "machine", l1.id, [], {"criticality": 3})
        with pytest.raises(StoreInvalidInput):
            bulk.plan(s, "machine", l1.id, [uuid.uuid4()] * 1 + [uuid.uuid4() for _ in range(bulk.B.MAX_ROWS)], {"criticality": 3})


def test_another_tenant_cannot_open_or_undo(a, b):
    with a() as s:
        p, l1, _ = world(s)
        m = machines.create(s, l1.id, "Capper")
        res = bulk.apply(s, by(s), "machine", l1.id, [m.id], {"criticality": 4})
        line, mid, batch = l1.id, m.id, res["batch_id"]
    with b() as s:
        with pytest.raises(StoreNotFound):
            bulk.plan(s, "machine", line, [mid], {"criticality": 1})
        with pytest.raises(StoreNotFound):
            bulk.undo(s, batch)


def test_copy_pm_plan_diff_then_copy(a):
    with a() as s:
        p, l1, l2 = world(s)
        c1, f1 = machines.create(s, l1.id, "Capper"), machines.create(s, l1.id, "Labeler")
        c2 = machines.create(s, l2.id, "capper")
        task(s, c1, "Lubricate", 30), task(s, c1, "Check belt", 7), task(s, f1, "Calibrate", 90), task(s, c2, "Check belt", 14)
        pl = bulk.copy_plan(s, "pm_plan", l1.id, l2.id)
        assert pl["summary"] == {"new": 1, "differs": 1, "same": 0, "blocked": 1} and pl["how"] == "direct"
        assert not [t for t in pm.list_tasks(s, machine_id=c2.id).items if t.title == "Lubricate"]    # the diff changed nothing
        got = bulk.copy_apply(s, by(s), "pm_plan", l1.id, l2.id, None)
        assert got["copied"] == 2
        tasks = {t.title: t for t in pm.list_tasks(s, machine_id=c2.id).items}
        assert tasks["Lubricate"].interval_days == 30 and tasks["Check belt"].interval_days == 7
        with pytest.raises(StoreInvalidInput):                               # now everything is the same or blocked
            bulk.copy_apply(s, by(s), "pm_plan", l1.id, l2.id, None)
        with pytest.raises(StoreInvalidInput):
            bulk.copy_plan(s, "pm_plan", l1.id, l1.id)


def _rounds(s, p, line, rows):
    pid = lb.ensure_page(s, (s.user_id, "Erin"), line_id=line.id)
    sec = lb.add_section(s, pid, "rounds", "Daily round", (s.user_id, "Erin"))
    content = {"columns": [{"key": k, "label": k, "unit": ""} for k in ("check", "machine", "type", "min", "max")], "rows": rows}
    s.conn.execute(text("update book_section set version = 1, content = cast(:c as jsonb) where id = :i"), {"c": json.dumps(content), "i": sec["id"]})
    return sec["id"]


def test_copy_round_checklist_becomes_a_change_request(a):
    with a() as s:
        p, l1, l2 = world(s)
        _rounds(s, p, l1, [{"id": "a", "cells": {"check": "Air pressure", "machine": "Capper", "type": "reading", "min": "5", "max": "7"}},
                           {"id": "b", "cells": {"check": "Guard closed", "machine": "Capper", "type": "ok"}}])
        to = _rounds(s, p, l2, [{"id": "z", "cells": {"check": "Air pressure", "machine": "Capper", "type": "reading", "min": "4", "max": "7"}}])
        pl = bulk.copy_plan(s, "round_checklist", l1.id, l2.id)
        assert pl["summary"] == {"new": 1, "differs": 1, "same": 0, "blocked": 0} and pl["how"] == "change_request"
        got = bulk.copy_apply(s, by(s), "round_checklist", l1.id, l2.id, None)
        assert got["copied"] == 2 and got["change_ref"]
        sec = lb.get_section(s, to)
        assert sec["version"] == 1 and len(sec["content"]["rows"]) == 1          # the approved checklist is untouched
    with a() as s:
        l3, l4 = (lines.create(s, plants.create(s, f"P{i}").id, f"Line {i}") for i in (3, 4))
        with pytest.raises(StoreInvalidInput, match="no published operator round"):
            bulk.copy_plan(s, "round_checklist", l3.id, l4.id)


def test_copy_stop_reasons_before_and_after_go_live(a):
    with a() as s:
        p, l1, l2 = world(s)
        m1, m2 = machines.create(s, l1.id, "Capper"), machines.create(s, l2.id, "Capper")
        loss_tree.start_sample(s, p.id, by(s))
        leaf = loss_tree.read_tree(s, p.id)["reasons"][0]["id"]
        loss_tree.save_map(s, p.id, [{"code": "E-101", "reason_id": leaf, "machine_id": m1.id}], by(s))
        pl = bulk.copy_plan(s, "stop_reasons", l1.id, l2.id)
        assert pl["summary"]["new"] == 1 and pl["how"] == "direct"
        assert bulk.copy_apply(s, by(s), "stop_reasons", l1.id, l2.id, None)["copied"] == 1
        assert [e["machine_id"] for e in loss_tree.read_fault_map(s, p.id) if str(e["machine_id"]) == str(m2.id)]
        loss_tree.go_live(s, p.id, by(s))
        assert bulk.copy_plan(s, "stop_reasons", l1.id, l2.id)["how"] == "change_request"


def paste(s, target, scope, text_, write):
    h, grid = bulk.B.read_paste(text_)
    return bulk.paste_rows(s, target, scope, bulk.B.mapped_rows(target, h, grid, bulk.B.guess_mapping(target, h)), write=write)


def test_paste_pm_preview_stores_nothing_and_lists_bad_rows(a):
    with a() as s:
        p, l1, _ = world(s)
        m = machines.create(s, l1.id, "Capper")
        sheet = "Machine\tTask\tType\tDays\nCapper\tLubricate\tlubrication\t30\nCapper\tCheck belt\t\t7\nNope\tX\t\t5\nCapper\tBad days\t\tabc\nCapper\tNo interval\t\t\n"
        pv = paste(s, "pm", l1.id, sheet, False)
        assert (pv["would_add"], len(pv["rejected"]), pv["stored"]) == (2, 3, False)
        assert {r["row"] for r in pv["rejected"]} == {3, 4, 5}
        assert "no machine called" in next(r["message"] for r in pv["rejected"] if r["row"] == 3)
        assert pm.list_tasks(s, machine_id=m.id).items == []
        done = paste(s, "pm", l1.id, sheet, True)
        assert done["written"] == 2 and len(pm.list_tasks(s, machine_id=m.id).items) == 2
        again = paste(s, "pm", l1.id, "Machine\tTask\tDays\nCapper\tlubricate\t45\n", True)
        assert again["would_update"] == 1 and [t.interval_days for t in pm.list_tasks(s, machine_id=m.id).items if t.title == "Lubricate"] == [45]


def test_paste_machines_and_spares(a):
    with a() as s:
        p, l1, _ = world(s)
        machines.create(s, l1.id, "Existing")
        pv = paste(s, "machines", l1.id, "Name\tCriticality\nNew one\t4\nexisting\t2\nToo high\t9\n", True)
        assert pv["written"] == 1 and {r["row"] for r in pv["rejected"]} == {2, 3}
        assert [m.name for m in machines.list(s, l1.id).items if m.name == "New one"] == ["New one"]
        pv = paste(s, "spares", p.id, "Part number\tQty\tMin\tBin\n6ES7 214-1AG40-0XB0\t4\t1\tA1\n\tx\t\t\n1756-L83E\tmany\t\t\n", False)
        assert pv["would_add"] == 1 and len(pv["rejected"]) == 2 and pv["written"] == 0
        done = paste(s, "spares", p.id, "Part number\tQty\n6ES7 214-1AG40-0XB0\t4\n", True)
        assert done["written"] == 1
        again = paste(s, "spares", p.id, "Part number\tQty\n6ES7 214-1AG40-0XB0\t6\n", False)
        assert again["would_update"] == 1


def test_paste_limits(a):
    with a() as s:
        p, l1, _ = world(s)
        with pytest.raises(StoreInvalidInput):
            bulk.paste_rows(s, "pm", l1.id, [], write=False)
        with pytest.raises(StoreInvalidInput):
            bulk.paste_rows(s, "colours", l1.id, [{"row": 1}], write=False)
        with pytest.raises(StoreNotFound):
            bulk.paste_rows(s, "pm", uuid.uuid4(), [{"row": 1}], write=False)


def test_ticket_batch_priority_preview_leaves_no_trace_and_undoes(a):
    from store import tickets, ticket_views as tv
    with a() as s:
        p, l1, _ = world(s)
        me = (s.user_id, "Erin")
        ts = [tickets.create(s, p.id, title=f"T{i}", by=me, owner=me, priority="low") for i in range(3)]
        ids = [t["id"] for t in ts]
        pv = tv.preview_batch(s, p.id, me, ids, "priority", {"priority": "urgent"})
        assert pv["changed"] == 3 and pv["items"][0]["before"]["priority"] == "low" and pv["items"][0]["after"]["priority"] == "urgent"
        assert all(tickets.get(s, i)["priority"] == "low" for i in ids)                    # nothing kept
        assert s.conn.execute(text("select count(*) from ticket_batch")).scalar_one() == 0
        assert all(len(tickets.get(s, i)["events"]) == len(ts[0]["events"]) for i in ids)
        done = tv.run_batch(s, p.id, me, ids, "priority", {"priority": "urgent"})
        assert done["changed"] == 3 and all(tickets.get(s, i)["priority"] == "urgent" for i in ids)
        assert tv.run_batch(s, p.id, me, ids, "priority", {"priority": "urgent"})["changed"] == 0
        assert tv.undo_batch(s, done["batch_id"], me)["changed"] == 3
        assert all(tickets.get(s, i)["priority"] == "low" for i in ids)
        with pytest.raises(StoreInvalidInput):
            tv.run_batch(s, p.id, me, ids, "priority", {"priority": "whenever"})
