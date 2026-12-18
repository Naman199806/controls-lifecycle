"""Coverage for store.ticket_views: saved views, bulk batches (run, preview, undo), mentions, extras."""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from store import lines, plants, projects, routing, tenant_session, ticket_views as tv, tickets
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


@pytest.fixture(autouse=True)
def _clean_batches(engine):
    """Other tests count ticket_batch and notification_event rows per tenant; leave none behind."""
    yield
    with engine.begin() as conn:
        conn.execute(text("delete from ticket_batch"))
        conn.execute(text("delete from notification_event"))      # mentions emit events; another test counts them


def _tag():
    return uuid.uuid4().hex[:6]


def person(engine, tenants, name, role="member"):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                     {"t": tenants[0].tenant_id, "u": uid, "r": role})
    return (uid, name)


def code(exc):
    return exc.value.details["ticket_code"]


@pytest.fixture
def env(a, engine, tenants):
    me = (tenants[0].user_id, "Admin")
    with a() as s:
        p = plants.create(s, f"TV {_tag()}")
        ln = lines.create(s, p.id, "L1")
    return p, ln, me


def mk(s, p, me, **kw):
    return tickets.create(s, p.id, title=kw.pop("title", f"T {_tag()}"), by=me, owner=me, **kw)


def test_views_save_list_delete(engine, tenants, a, b, env):
    p, ln, me = env
    with a() as s:
        team = routing.save_team(s, p.id, name=f"Team {_tag()}", members=[me])
        v = tv.save_view(s, p.id, name="  Mine  ", scope="personal", config={"status": "open"})
        v2 = tv.save_view(s, p.id, name="mine", scope="personal", config={"status": "done"})     # replaces by name
        t = tv.save_view(s, p.id, name="Shared", scope="team", config={}, team_id=team)
        names = [x["name"] for x in tv.list_views(s, p.id)]
        assert names.count("Mine") + names.count("mine") == 1 and "Shared" in names
        assert tv.get_view(s, v2["id"])["config"] == {"status": "done"} and tv.get_view(s, t["id"])["team_id"] == team
        for kw, c in (({"name": " "}, "TICKET_VIEW_NAME_REQUIRED"), ({"scope": "x"}, "TICKET_VIEW_SCOPE_UNKNOWN"),
                      ({"config": {"k": "x" * 4001}}, "TICKET_VIEW_TOO_LARGE")):
            args = {"name": "n", "scope": "personal", "config": {}, **kw}
            with pytest.raises(StoreInvalidInput) as e:
                tv.save_view(s, p.id, **args)
            assert code(e) == c
        with pytest.raises(StoreNotFound):
            tv.save_view(s, uuid.uuid4(), name="n", scope="personal", config={})
        with pytest.raises(StoreNotFound):
            tv.get_view(s, uuid.uuid4())
        tv.delete_view(s, v2["id"])
        with pytest.raises(StoreNotFound):
            tv.delete_view(s, v2["id"])
    other = person(engine, tenants, "Other")
    with tenant_session(engine, tenants[0].tenant_id, other[0]) as s:
        assert tv.list_views(s, p.id) == []                           # a team's view is for that team only
        assert tv.get_view(s, t["id"])["mine"] is False             # a shared link still opens
        with pytest.raises(StoreNotFound):
            tv.delete_view(s, t["id"])                                  # not the owner: invisible to delete
    with b() as s:
        assert tv.list_views(s, p.id) == []
        with pytest.raises(StoreNotFound):
            tv.get_view(s, t["id"])


def test_view_limit(a, env):
    p, ln, me = env
    with a() as s:
        for i in range(tv.MAX_VIEWS):
            tv.save_view(s, p.id, name=f"v{i}", scope="personal", config={})
        with pytest.raises(StoreInvalidInput) as e:
            tv.save_view(s, p.id, name="one more", scope="personal", config={})
        assert code(e) == "TICKET_VIEW_LIMIT"


def test_list_extras(a, b, env):
    p, ln, me = env
    with a() as s:
        t = mk(s, p, me)
        tickets.add_link(s, t["id"], me, kind="related", target="stop", ref="stop-1", label="Stop 1", href="/stops/1")
        mk(s, p, me)
        got = tv.list_extras(s, p.id)
        assert [x["stop_label"] for x in got if x["ticket_id"] == t["id"]] == ["Stop 1"]
        assert len(tv.list_extras(s, p.id, limit=0)) <= 1
    with b() as s:
        assert tv.list_extras(s, p.id) == []


def test_batch_actions_preview_and_undo(engine, tenants, a, b, env):
    p, ln, me = env
    other = person(engine, tenants, "Bee")
    with a() as s:
        t1, t2 = mk(s, p, me), mk(s, p, me, assignees=[other])
        ids = [t1["id"], t2["id"]]
        # assign
        r = tv.run_batch(s, p.id, me, ids, "assign", {"assignee": other})
        assert r["changed"] == 1
        assert tickets.get(s, t1["id"])["assignees"][0]["user_id"] == str(other[0])
        u = tv.undo_batch(s, r["batch_id"], me)
        assert u["changed"] == 1 and tickets.get(s, t1["id"])["assignees"] == []
        with pytest.raises(StoreInvalidTransition) as e:
            tv.undo_batch(s, r["batch_id"], me)
        assert code(e) == "TICKET_BATCH_UNDONE"
        with pytest.raises(StoreNotFound):
            tv.undo_batch(s, uuid.uuid4(), me)
        assert tv.run_batch(s, p.id, me, ids, "assign", {"assignee": None})["changed"] == 1      # t2 unassigned
        # label
        r = tv.run_batch(s, p.id, me, ids, "label", {"label": "Urgent-ish"})
        assert r["changed"] == 2 and tv.run_batch(s, p.id, me, ids, "label", {"label": "urgent-ish"})["changed"] == 0
        assert tv.run_batch(s, p.id, me, ids, "label", {})["changed"] == 0
        assert tv.undo_batch(s, r["batch_id"], me)["changed"] == 2
        # due
        d = date.today() + timedelta(days=3)
        r = tv.run_batch(s, p.id, me, ids, "due", {"due_on": d})
        assert r["changed"] == 2 and tv.run_batch(s, p.id, me, ids, "due", {"due_on": d})["changed"] == 0
        tickets.update_fields(s, t1["id"], me, due_on=date.today())                           # changed since
        u = tv.undo_batch(s, r["batch_id"], me)
        assert u["changed"] == 1 and len(u["skipped"]) == 1
        # priority
        r = tv.run_batch(s, p.id, me, ids, "priority", {"priority": "urgent"})
        assert r["changed"] == 2 and tv.run_batch(s, p.id, me, ids, "priority", {"priority": "urgent"})["changed"] == 0
        assert tv.undo_batch(s, r["batch_id"], me)["changed"] == 2
        # status, with preview leaving no trace
        pv = tv.preview_batch(s, p.id, me, ids, "status", {"status": "in_progress"})
        assert pv["changed"] == 2 and pv["items"][0]["after"]["status"] == "in_progress"
        assert tickets.get(s, t1["id"])["status"] != "in_progress"
        r = tv.run_batch(s, p.id, me, ids, "status", {"status": "in_progress"})
        assert tv.run_batch(s, p.id, me, ids, "status", {"status": "in_progress"})["changed"] == 0
        w = tv.run_batch(s, p.id, me, ids, "status", {"status": "waiting"})
        assert w["changed"] == 0 and len(w["skipped"]) == 2                                   # waiting needs a reason
        done = tv.run_batch(s, p.id, me, ids, "status", {"status": "done", "close_reason": "fixed"})
        assert done["changed"] == 2
        assert tv.undo_batch(s, done["batch_id"], me)["changed"] == 2
        # validation
        for action, value, c in (("zzz", {}, "TICKET_BATCH_ACTION_UNKNOWN"), ("status", {"status": "x"}, "TICKET_STATUS_UNKNOWN"),
                                 ("priority", {"priority": "x"}, "TICKET_PRIORITY_UNKNOWN"),
                                 ("status", {"status": "done", "close_reason": "duplicate"}, "TICKET_BATCH_DUPLICATE"),
                                 ("project", {}, "TICKET_BATCH_PROJECT_REQUIRED")):
            with pytest.raises(StoreInvalidInput) as e:
                tv.run_batch(s, p.id, me, ids, action, value)
            assert code(e) == c
        for bad in ([], [uuid.uuid4()] * 0, [uuid.uuid4() for _ in range(tv.MAX_BATCH + 1)]):
            with pytest.raises(StoreInvalidInput) as e:
                tv.run_batch(s, p.id, me, bad, "priority", {"priority": "low"})
            assert code(e) == "TICKET_BATCH_SIZE"
        ghost = tv.run_batch(s, p.id, me, [uuid.uuid4()], "priority", {"priority": "low"})
        assert ghost["changed"] == 0 and len(ghost["skipped"]) == 1
        # label limit
        many = mk(s, p, me, labels=[f"l{i}" for i in range(tickets.MAX_LABELS)])
        lim = tv.run_batch(s, p.id, me, [many["id"]], "label", {"label": "extra"})
        assert lim["skipped"] and lim["changed"] == 0
        keep = t1["id"]
    with b() as s:                                                      # tenant B cannot touch tenant A's tickets
        pb = plants.create(s, f"TVB {_tag()}")
        res = tv.run_batch(s, pb.id, me, [keep], "priority", {"priority": "low"})
        assert res["changed"] == 0 and len(res["skipped"]) == 1
        with pytest.raises(StoreNotFound):
            tv.undo_batch(s, r["batch_id"], me)


def test_batch_project_move_and_undo(a, b, env):
    p, ln, me = env
    with a() as s:
        proj1 = projects.create(s, ln.id, title="P1", kind="improvement", owner_name="Own")
        proj2 = projects.create(s, ln.id, title="P2", kind="improvement", owner_name="Own")
        t = mk(s, p, me)
        ids = [t["id"]]
        r = tv.run_batch(s, p.id, me, ids, "project", {"project_id": proj1.id})
        assert r["changed"] == 1 and tickets.get(s, t["id"])["project_id"] == proj1.id
        assert tv.run_batch(s, p.id, me, ids, "project", {"project_id": proj1.id})["changed"] == 0     # already there
        r2 = tv.run_batch(s, p.id, me, ids, "project", {"project_id": proj2.id})                      # moved from proj1
        assert r2["changed"] == 1
        miss = tv.run_batch(s, p.id, me, ids, "project", {"project_id": uuid.uuid4()})
        assert miss["skipped"]
        u = tv.undo_batch(s, r2["batch_id"], me)
        assert u["changed"] == 1 and tickets.get(s, t["id"])["project_id"] == proj1.id
        u1 = tv.undo_batch(s, r["batch_id"], me)
        assert u1["changed"] == 1 and tickets.get(s, t["id"])["project_id"] is None
        r3 = tv.run_batch(s, p.id, me, ids, "project", {"project_id": proj1.id})
        s.conn.execute(text("delete from project_item where ticket_id = :t"), {"t": t["id"]})
        gone = tv.undo_batch(s, r3["batch_id"], me)
        assert gone["changed"] == 0 and len(gone["skipped"]) == 1


def test_mentions(engine, tenants, a, b, env):
    p, ln, me = env
    ann = person(engine, tenants, "Ann Lee")
    bob = person(engine, tenants, "Bob")
    with a() as s:
        t = mk(s, p, me, restricted=True)
        tickets.add_comment(s, t["id"], me, "hey @Ann Lee and @Bob and @Admin", people=[ann, bob, me])
        t2 = mk(s, p, me)
        c = tickets.add_comment(s, t2["id"], me, "hey @Ann Lee", people=[ann])
    with tenant_session(engine, tenants[0].tenant_id, ann[0]) as s:
        got = tv.my_mentions(s)
        assert [m["ticket_id"] for m in got] == [t2["id"]]            # the restricted ticket's mention is hidden by RLS
        assert tv.my_mentions(s, limit=0)
    with b() as s:
        assert tv.my_mentions(s) == []
    with a() as s:
        assert tv.record_mentions(s, t2["id"], uuid.uuid4(), me, []) == []
        assert tv.record_mentions(s, uuid.uuid4(), uuid.uuid4(), me, [ann[0]]) == []
    a_id, b_id = uuid.uuid4(), uuid.uuid4()
    assert tv.mention_targets(a_id, [b_id, b_id, a_id, uuid.uuid4()], {a_id, b_id}, False, set()) == [b_id]
    assert tv.mention_targets(a_id, [b_id], {a_id, b_id}, True, set()) == []
    assert tv.changed_since("label", {"labels": ["a", "b"]}, {"labels": ["b", "a"]}) is False
    assert tv.changed_since("priority", {"priority": "low"}, {"priority": "high"}) is True
