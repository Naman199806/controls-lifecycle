"""Coverage for store.weekly_review over a real Postgres: the rows behind a line's week, frozen snapshots, and the review
meeting (scope, agenda, attendance, actions carried over, summary). Other companies never see any of it."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import department_work as DW
from store import lines, machines, plants, projects, tenant_session, tickets
from store import weekly_review as W
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW, TODAY, MONDAY
    NOW = datetime.now(timezone.utc).replace(microsecond=0)
    TODAY = NOW.date()
    MONDAY = TODAY - timedelta(days=TODAY.weekday())


@pytest.fixture(autouse=True)
def _no_events_left(engine):
    """The review summary emits a notification event; another test counts them per tenant."""
    yield
    with engine.begin() as conn:
        conn.execute(text("delete from notification_event"))


def tag() -> str:
    return uuid.uuid4().hex[:6]


def member(engine, tenant_id, role="member"):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                     {"t": tenant_id, "u": uid, "r": role})
    return uid


def world(s):
    t = tag()
    p = plants.create(s, f"Review plant {t}")
    ln = lines.create(s, p.id, f"Review line {t}")
    return p, ln, machines.create(s, ln.id, f"Review machine {t}")


def code(fn, *args, **kw):
    with pytest.raises((StoreInvalidInput, StoreInvalidTransition)) as e:
        fn(*args, **kw)
    return e.value.details.get("code") or e.value.details.get("field")


# ---- the rows behind one line's week ------------------------------------------------------------------------------

def test_line_refs_and_the_week_inputs(a, b):
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        ref = W.line_ref(s, ln.id)
        assert (ref.name, ref.tz, ref.sample, ref.plant_id) == (ln.name, "UTC", False, p.id)
        s.conn.execute(text("insert into line_setup (line_id, tenant_id, sample) values (:l, :t, true)"), {"l": ln.id, "t": s.tenant_id})
        assert W.line_ref(s, ln.id).sample is True
        assert ln.id in [x.id for x in W.lines_with_tz(s)]
        with pytest.raises(StoreNotFound):
            W.line_ref(s, uuid.uuid4())
        # a verified fix with a machine and a fault code, a team's tickets, an open project and a published book change
        fix = tickets.create(s, p.id, title="Replace valve", by=by, owner=by, line_id=ln.id, machine_id=m.id, fault_code=" F21 ", team="Maintenance")
        tickets.set_status(s, fix["id"], by, "in_progress")
        tickets.set_status(s, fix["id"], by, "done", close_reason="fixed")
        tickets.set_status(s, fix["id"], by, "verified")
        s.conn.execute(text("update ticket_event set at = :a where ticket_id = :t and kind = 'status'"), {"a": NOW - timedelta(days=30), "t": fix["id"]})
        shut = tickets.create(s, p.id, title="Closed job", by=by, owner=by, line_id=ln.id, team="Maintenance")
        tickets.set_status(s, shut["id"], by, "in_progress")
        tickets.set_status(s, shut["id"], by, "done", close_reason="fixed")
        late = tickets.create(s, p.id, title="Late job", by=by, owner=by, line_id=ln.id, team="Maintenance", due_on=TODAY - timedelta(days=3))
        tickets.create(s, p.id, title="Secret job", by=by, owner=by, line_id=ln.id, team="Maintenance", restricted=True, due_on=TODAY - timedelta(days=3))
        pr = projects.create(s, ln.id, title="Running project", kind="improvement", owner_name="Ada", owner_id=s.user_id, status="in_progress")
        projects.add_update(s, pr.id, "note", "Moving on")
        projects.create(s, ln.id, title="An idea", kind="improvement", owner_name="Ada", status="idea")
        from store import line_book
        page_id = line_book.ensure_page(s, by, line_id=ln.id)
        for ref_no, status, pub in (("LB-9001", "published", NOW - timedelta(days=1)), ("LB-9002", "published", NOW - timedelta(days=40)),
                                    ("LB-9003", "in_review", None)):
            s.conn.execute(text("insert into book_change (id, tenant_id, plant_id, ref, kind, page_id, section_type, status, title, requested_by_name, "
                                "published_at) values (:i, :t, :p, :r, 'make_general', :pg, 'general', :st, 'Change', 'Ada', :pub)"),
                           {"i": uuid.uuid4(), "t": s.tenant_id, "p": p.id, "r": ref_no, "pg": page_id, "st": status, "pub": pub})
        # old stops of the fix's own machine and fault are kept for crediting; others that old are dropped
        old = NOW - timedelta(days=40)
        for k, reason in (("a", "F21"), ("b", "Other")):
            s.conn.execute(text("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code) "
                                "values (:i, :t, :l, :m, :k, :a, :b, :r)"),
                           {"i": uuid.uuid4(), "t": s.tenant_id, "l": ln.id, "m": m.id, "k": k + uuid.uuid4().hex, "a": old, "b": old + timedelta(minutes=5), "r": reason})
        start, end = NOW - timedelta(days=3), NOW + timedelta(days=1)

        class Quality:
            def reason_coverage(self, s_, line_id, a_, b_):
                return 0.5

            def trust_badges(self, s_, line_id, a_, b_):
                return [{"kpi": "oee"}]

        ref = W.line_ref(s, ln.id)
        got = W.read_inputs(s, ref, start=start, end=end, due_before=TODAY, quality=Quality())
        assert got["line_name"] == ln.name and got["sample"] is True and got["coverage"] == 0.5 and got["badges"] == [{"kpi": "oee"}]
        assert [f["number"] for f in got["fixes"]] == [fix["number"]] and got["fixes"][0]["fault"] == "F21"
        assert [r.reason_code for r in got["events"]] == ["F21"]                              # the other old stop is dropped
        team = next(t for t in got["teams"] if t["team"] == "Maintenance")
        assert team["opened"] == 3 and team["closed"] == 1 and team["overdue"] == 1            # the restricted ticket is left out
        assert [x["title"] for x in got["projects"]] == ["Running project"] and got["projects"][0]["last_update"] == TODAY
        assert [x["ref"] for x in got["book"]] == ["LB-9001"]
        plain = W.read_inputs(s, ref, start=start, end=end, due_before=TODAY)
        assert plain["coverage"] is None and plain["badges"] is None
        lid = ln.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            W.line_ref(s, lid)
        assert lid not in [x.id for x in W.lines_with_tz(s)]


# ---- snapshots ----------------------------------------------------------------------------------------------------

def test_a_snapshot_is_never_overwritten_and_is_private(a, b):
    with a() as s:
        p, ln, m = world(s)
        kw = dict(tz="UTC", window_from=NOW - timedelta(days=7), window_to=NOW, sample=False)
        assert W.get_snapshot(s, ln.id, MONDAY) is None and not W.has_snapshot(s, ln.id, MONDAY)
        assert W.save_snapshot(s, ln.id, week_start=MONDAY, report={"oee": 71.5, "when": NOW}, **kw) is True
        assert W.save_snapshot(s, ln.id, week_start=MONDAY, report={"oee": 1}, **kw) is False        # never overwritten
        for i in range(1, 4):
            W.save_snapshot(s, ln.id, week_start=MONDAY - timedelta(days=7 * i), report={"i": i}, tz="UTC",
                            window_from=NOW - timedelta(days=14), window_to=NOW - timedelta(days=7), sample=i == 2)
        snap = W.get_snapshot(s, ln.id, MONDAY)
        assert snap["report"]["oee"] == 71.5 and snap["sample"] is False and snap["line_id"] == str(ln.id)
        assert W.has_snapshot(s, ln.id, MONDAY)
        listed = W.list_snapshots(s, ln.id)
        assert [x["week_start"] for x in listed] == sorted((x["week_start"] for x in listed), reverse=True) and len(listed) == 4
        assert len(W.list_snapshots(s, ln.id, limit=0)) == 1 and len(W.list_snapshots(s, ln.id, limit=2)) == 2
        assert W.plant_for_line(s, ln.id) == p.id
        with pytest.raises(StoreNotFound):
            W.save_snapshot(s, uuid.uuid4(), week_start=MONDAY, report={}, **kw)
        with pytest.raises(StoreNotFound):
            W.list_snapshots(s, uuid.uuid4())
        with pytest.raises(StoreNotFound):
            W.plant_for_line(s, uuid.uuid4())
        lid = ln.id
    with b() as s:
        assert W.get_snapshot(s, lid, MONDAY) is None and not W.has_snapshot(s, lid, MONDAY)
        with pytest.raises(StoreNotFound):
            W.list_snapshots(s, lid)
        with pytest.raises(StoreNotFound):
            W.save_snapshot(s, lid, week_start=MONDAY, report={}, **kw)


# ---- the meeting: scope and facts ---------------------------------------------------------------------------------

def test_scope_resolution_and_its_errors(a, b):
    with a() as s:
        p, ln, m = world(s)
        line = W.scope_of(s, "line", str(ln.id))
        assert (line.kind, line.name, line.plant_id, line.line_ids) == ("line", ln.name, p.id, (ln.id,))
        plant = W.scope_of(s, "plant", str(p.id))
        assert plant.line_ids == (ln.id,) and plant.name == p.name
        dept = W.scope_of(s, "department", "plant_leadership", plant_id=p.id)
        assert dept.name == "Plant leadership" and dept.ref == "plant_leadership"
        assert code(W.scope_of, s, "line", "not-a-uuid") == "scope_ref" and code(W.scope_of, s, "plant", "nope") == "scope_ref"
        assert code(W.scope_of, s, "department", "plant_leadership") == "plant_id"
        assert code(W.scope_of, s, "department", "janitors", plant_id=p.id) == "department"
        assert code(W.scope_of, s, "galaxy", "x") == "scope"
        for args, kw in ((("line", str(uuid.uuid4())), {}), (("plant", str(uuid.uuid4())), {}), (("department", "plant_leadership"), {"plant_id": uuid.uuid4()})):
            with pytest.raises(StoreNotFound):
                W.scope_of(s, *args, **kw)
        pid, lid = p.id, ln.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            W.scope_of(s, "line", str(lid))
        with pytest.raises(StoreNotFound):
            W.scope_of(s, "plant", str(pid))
        with pytest.raises(StoreNotFound):
            W.scope_of(s, "department", "plant_leadership", plant_id=pid)


def test_the_facts_an_agenda_is_made_from(a, b):
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        l, pl, dp = (W.scope_of(s, "line", str(ln.id)), W.scope_of(s, "plant", str(p.id)), W.scope_of(s, "department", "plant_leadership", plant_id=p.id))
        late = tickets.create(s, p.id, title="Late one", by=by, owner=by, line_id=ln.id, due_on=TODAY - timedelta(days=2))
        tickets.create(s, p.id, title="Hidden late", by=by, owner=by, line_id=ln.id, due_on=TODAY - timedelta(days=2), restricted=True)
        tickets.create(s, p.id, title="Not late", by=by, owner=by, line_id=ln.id, due_on=TODAY + timedelta(days=2))
        for scope in (l, pl):
            got = W.overdue_tickets(s, scope, TODAY)
            assert [x["title"] for x in got] == ["Late one"] and got[0]["number"] == f"#{late['number']}"
        assert W.overdue_tickets(s, dp, TODAY) == []
        wk = DW.create(s, p.id, "escalation", {"reason": "x"}, by, line_id=ln.id)
        s.conn.execute(text("update ticket set due_on = :d where id = :t"), {"d": TODAY - timedelta(days=1), "t": wk["ticket"]["id"]})
        assert [x["title"] for x in W.overdue_tickets(s, dp, TODAY)] == [wk["ticket"]["title"]]
        pr = projects.create(s, ln.id, title="Quality project", kind="improvement", owner_name="Ada", owner_id=s.user_id, status="planned")
        s.conn.execute(text("update department_work set project_id = :p where ticket_id = :t"), {"p": pr.id, "t": wk["ticket"]["id"]})
        for scope in (l, pl, dp):
            assert [x["title"] for x in W.scope_projects(s, scope)] == ["Quality project"]
        from store import line_book
        page_id = line_book.ensure_page(s, by, line_id=ln.id)
        s.conn.execute(text("insert into book_change (id, tenant_id, plant_id, ref, kind, page_id, section_type, status, title, requested_by_name) "
                            "values (:i, :t, :p, 'LB-9101', 'make_general', :pg, 'general', 'in_review', 'Waiting', 'Ada')"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "p": p.id, "pg": page_id})
        assert [x["ref"] for x in W.book_waiting(s, l)] == ["LB-9101"] and [x["ref"] for x in W.book_waiting(s, pl)] == ["LB-9101"]
        assert W.book_waiting(s, dp) == []
        # plant goals: accepted ones only, the newest per KPI
        per = uuid.uuid4()
        s.conn.execute(text("insert into goal_period (id, tenant_id, name, starts_on, ends_on) values (:i, :t, :n, :a, :b)"),
                       {"i": per, "t": s.tenant_id, "n": f"P{tag()}", "a": TODAY - timedelta(days=30), "b": TODAY + timedelta(days=60)})
        for kpi, agreement, target, age in (("oee", "accepted", 80.0, 5), ("oee", "accepted", 85.0, 1), ("mttr", "proposed", 20.0, 1)):
            s.conn.execute(text(
                "insert into goal (id, tenant_id, kpi_key, owner_kind, owner_id, target, baseline, due, status, title, direction, period_id, person_id, "
                "person_name, agreement, proposed_by, start_on, updated_at) values (:i, :t, :k, 'plant', :o, :tg, 50, :d, 'on_track', 'G', 'up', :p, :u, 'X', "
                ":ag, :u, :st, now() - make_interval(days => :age))"),
                {"i": uuid.uuid4(), "t": s.tenant_id, "k": kpi, "o": p.id, "tg": target, "d": TODAY + timedelta(days=20), "p": per, "u": s.user_id,
                 "ag": agreement, "st": TODAY - timedelta(days=10), "age": age})
        assert W.plant_goal_targets(s, p.id) == {"oee": 85.0}
        pid, lid = p.id, ln.id
    with b() as s:
        scopes = [W.Scope("line", str(lid), "x", pid, (lid,)), W.Scope("plant", str(pid), "x", pid)]
        for sc in scopes:
            assert W.overdue_tickets(s, sc, TODAY) == [] and W.scope_projects(s, sc) == [] and W.book_waiting(s, sc) == []
        assert W.plant_goal_targets(s, pid) == {}


# ---- the meeting itself -------------------------------------------------------------------------------------------

def test_a_meeting_is_made_once_planned_run_and_closed(engine, tenants, a, b):
    t = tenants[0].tenant_id
    other = member(engine, t)
    with a() as s:
        p, ln, m = world(s)
        scope = W.scope_of(s, "line", str(ln.id))
        items = [{"position": 0, "kind": "tickets", "title": "Overdue tickets", "rule": "r", "facts": [{"n": 1}], "planned_seconds": 90},
                 {"position": 1, "kind": "projects", "title": "Projects"}]
        owner = s.user_id
        mt, created = W.create_meeting(s, scope, MONDAY, items, by=owner, by_name="Ada")
        assert created and mt["status"] == "planned" and mt["created_by"] == str(owner)
        again, created2 = W.create_meeting(s, scope, MONDAY, [{"position": 0, "kind": "x", "title": "ignored"}], by=owner, by_name="Ada")
        assert not created2 and again["id"] == mt["id"]
        mid = UUID_(mt["id"])
        listed = W.list_items(s, mid)
        assert [i["title"] for i in listed] == ["Overdue tickets", "Projects"] and listed[0]["facts"] == [{"n": 1}] and listed[1]["planned_seconds"] == 120
        assert W.find_meeting(s, scope, MONDAY)["id"] == mt["id"] and W.find_meeting(s, scope, MONDAY - timedelta(days=7)) is None
        with pytest.raises(StoreNotFound):
            W.get_meeting(s, uuid.uuid4())
        # the owner edits the agenda
        custom = W.add_item(s, mid, "  Safety   moment ", planned_seconds=60)
        assert custom["title"] == "Safety moment" and custom["kind"] == "custom" and custom["added_by_owner"] and custom["position"] == 2
        assert code(W.add_item, s, mid, "   ") == "title"
        order = [custom["id"], listed[1]["id"], listed[0]["id"]]
        assert [i["id"] for i in W.set_order(s, mid, order)] == order
        upd = W.update_item(s, mid, UUID_(custom["id"]), notes="  Talked about it  ", spent_seconds=99999999, hidden=True, planned_seconds=5000, title=" New  title ")
        assert (upd["notes"], upd["spent_seconds"], upd["hidden"], upd["planned_seconds"], upd["title"]) == ("Talked about it", 86400, True, 3600, "New title")
        assert code(W.update_item, s, mid, UUID_(custom["id"]), title="  ") == "title"
        assert W.update_item(s, mid, UUID_(custom["id"]))["title"] == "New title"                   # nothing to change
        with pytest.raises(StoreNotFound):
            W.update_item(s, mid, uuid.uuid4(), notes="x")
        # attendance: blank names and repeats are dropped
        att = W.set_attendance(s, mid, [{"id": str(owner), "name": " Ada  Admin "}, {"id": str(owner), "name": "Ada Admin"}, {"name": "Guest"},
                                        {"name": "guest"}, {"name": "  "}])
        assert att["attendees"] == [{"id": str(owner), "name": "Ada Admin"}, {"id": None, "name": "Guest"}]
        # actions: decisions need no owner; an action does
        dec = W.add_action(s, mid, kind="decision", text="Buy a spare")
        act = W.add_action(s, mid, kind="action", text="Order valve", item_id=UUID_(custom["id"]), owner=(owner, "Ada"), due_on=TODAY + timedelta(days=3))
        assert dec["owner_id"] is None and act["owner_name"] == "Ada" and act["outcome"] == "open" and len(W.list_actions(s, mid)) == 2
    with tenant_session(engine, t, other) as s:
        with pytest.raises(W.MeetingForbidden):
            W.add_item(s, mid, "Not yours")
        with pytest.raises(W.MeetingForbidden):
            W.set_order(s, mid, [])
        with pytest.raises(W.MeetingForbidden):
            W.update_item(s, mid, UUID_(listed[0]["id"]), hidden=True)
        assert W.add_item(s, mid, "Admin may", admin=True)["title"] == "Admin may"
        assert W.update_item(s, mid, UUID_(listed[0]["id"]), notes="Anyone may write notes")["notes"] == "Anyone may write notes"
    with a() as s:
        live = W.start_meeting(s, mid)
        assert live["status"] == "live" and live["started_at"] is not None
        assert W.start_meeting(s, mid)["started_at"] == live["started_at"]
        assert W.mark_summary_sent(s, mid) is True and W.mark_summary_sent(s, mid) is False
        closed = W.close_meeting(s, mid)
        assert closed["status"] == "closed" and closed["closed_at"] is not None
        assert W.close_meeting(s, mid)["closed_at"] == closed["closed_at"]
        for fn, args in ((W.add_item, ("x",)), (W.set_order, ([],)), (W.set_attendance, ([],)), (W.start_meeting, ()),
                         (W.add_action, ()), ):
            with pytest.raises(StoreInvalidTransition):
                fn(s, mid, *args, **({"kind": "decision", "text": "x"} if fn is W.add_action else {}))
        with pytest.raises(StoreInvalidTransition):
            W.update_item(s, mid, UUID_(listed[0]["id"]), notes="late")
        with pytest.raises(StoreInvalidTransition):
            W.close_action(s, UUID_(act["id"]), mid, "done", "x")
        lid, pid = ln.id, p.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            W.get_meeting(s, mid)
        assert W.list_items(s, mid) == [] and W.list_actions(s, mid) == []
        assert W.find_meeting(s, W.Scope("line", str(lid), "x", pid, (lid,)), MONDAY) is None


def UUID_(x):
    return uuid.UUID(str(x))


def test_open_actions_carry_to_the_next_meeting_and_are_closed_there(a, b):
    with a() as s:
        p, ln, m = world(s)
        scope = W.scope_of(s, "line", str(ln.id))
        owner = (s.user_id, "Ada")
        last, _ = W.create_meeting(s, scope, MONDAY - timedelta(days=7), [], by=s.user_id, by_name="Ada")
        lm = UUID_(last["id"])
        a1 = W.add_action(s, lm, kind="action", text="Fix guard", owner=owner)
        a2 = W.add_action(s, lm, kind="action", text="Order part", owner=owner)
        a3 = W.add_action(s, lm, kind="action", text="Clean up", owner=owner)
        W.add_action(s, lm, kind="decision", text="Decided")
        tk = tickets.create(s, p.id, title="Guard job", by=owner, owner=owner)
        s.conn.execute(text("update review_action set ticket_id = :t where id = :i"), {"t": tk["id"], "i": UUID_(a1["id"])})
        assert W.close_action(s, UUID_(a3["id"]), lm, "done", "Done at the time")["outcome"] == "done"
        nxt, _ = W.create_meeting(s, scope, MONDAY, [], by=s.user_id, by_name="Ada")
        nm = UUID_(nxt["id"])
        carried = W.open_actions(s, scope, MONDAY)
        assert [c["text"] for c in carried] == ["Fix guard", "Order part"]
        assert carried[0]["ticket_number"] == f"#{tk['number']}" and carried[0]["ticket_status"] == tk["status"] and carried[1]["ticket_id"] is None
        assert W.open_actions(s, scope, MONDAY - timedelta(days=7)) == []
        late = W.close_action(s, UUID_(a1["id"]), nm, "late", "Waiting for the part")
        assert late["outcome"] == "late" and late["closed_in_meeting_id"] == str(nm)
        assert [c["outcome"] for c in W.open_actions(s, scope, MONDAY)] == ["late", "open"]          # late carries again
        W.close_action(s, UUID_(a2["id"]), nm, "dropped", "No longer needed")
        with pytest.raises(StoreNotFound):
            W.close_action(s, UUID_(a2["id"]), nm, "done", "again")                                  # already closed
        with pytest.raises(StoreNotFound):
            W.close_action(s, uuid.uuid4(), nm, "done", "x")
        closed = W.carried_closed(s, nm)
        assert {(c["text"], c["outcome"]) for c in closed} == {("Fix guard", "late"), ("Order part", "dropped")}
        assert all(c["week_start"] == MONDAY - timedelta(days=7) for c in closed)
        assert [c["text"] for c in W.carried_closed(s, lm)] == ["Clean up"]
        sc = scope
    with b() as s:
        assert W.open_actions(s, sc, MONDAY) == [] and W.carried_closed(s, nm) == []


def test_the_summary_goes_out_once_per_meeting(engine, tenants, a):
    with a() as s:
        p, ln, m = world(s)
        scope = W.scope_of(s, "line", str(ln.id))
        mt, _ = W.create_meeting(s, scope, MONDAY, [], by=s.user_id, by_name="Ada")
        assert W.emit_summary(s, mt, "Weekly review summary", "/lines/x/review", [s.user_id, s.user_id]) is True
        assert W.emit_summary(s, mt, "Weekly review summary", "/lines/x/review", [s.user_id]) is False       # the dedupe key


def test_an_agenda_holds_a_bounded_number_of_items(a, monkeypatch):
    with a() as s:
        p, ln, m = world(s)
        mt, _ = W.create_meeting(s, W.scope_of(s, "line", str(ln.id)), MONDAY, [], by=s.user_id, by_name="Ada")
        monkeypatch.setattr(W, "MAX_ITEMS", 1)
        W.add_item(s, UUID_(mt["id"]), "First")
        assert code(W.add_item, s, UUID_(mt["id"]), "Second") == "items"


def test_an_action_without_an_owner_is_refused_by_the_table(a):
    from sqlalchemy.exc import IntegrityError

    with a() as s:
        p, ln, m = world(s)
        mt, _ = W.create_meeting(s, W.scope_of(s, "line", str(ln.id)), MONDAY, [], by=s.user_id, by_name="Ada")
        with pytest.raises(IntegrityError):
            W.add_action(s, UUID_(mt["id"]), kind="action", text="No owner")
