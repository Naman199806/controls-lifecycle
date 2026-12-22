"""Coverage for store.department_work over a real Postgres: requests per kind, the queue, PPAP status, approval of an
engineering change, ideas to projects, SLA escalation, stop causes, and tenant isolation. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import department_work as D
from store import lines, machines, plants, routing, tenant_session, tickets
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.tenants import TenantForbidden


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc)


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
    p = plants.create(s, f"Dept plant {t}")
    ln = lines.create(s, p.id, f"Dept line {t}")
    return p, ln, machines.create(s, ln.id, f"Dept machine {t}")


def make(s, plant, kind, form, by, **kw):
    return D.create(s, plant.id, kind, form, by, **kw)


FORMS = {
    "eng_change": {"what": "Move sensor", "why": "Jams", "affected": "Filler"},
    "standard_work": {"process": "Start-up", "change": "Add guard check"},
    "cycle_time_study": {"operation": "Capping", "why": "Slow"},
    "ci_idea": {"category": "speed", "idea": "Magnet at the chute\nsecond line"},
    "kaizen": {"area": "Packing", "goal": "Faster"},
    "a3": {"problem": "Scrap"},
    "npi_issue": {"issue": "Label", "product": "P1"},
    "ppap_item": {"element": "PFMEA", "due_on": "2099-01-31", "status": "in_progress"},
    "gate_review": {"launch": "P1", "gate": "G3"},
    "escalation": {"reason": "Stuck"},
}


def test_every_kind_can_be_requested_and_read_back(a, b):
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada Admin")
        made = {}
        for kind, form in FORMS.items():
            got = make(s, p, kind, form, by, line_id=ln.id, machine_id=m.id)
            made[kind] = got
            assert got["kind_key"] == kind and got["department_key"] == D.KINDS[kind].department_key
            assert got["author_name"] == "Ada Admin" and got["ticket"]["plant_id"] == p.id
        assert made["eng_change"]["approval"]["state"] == "pending" and len(made["eng_change"]["approval"]["teams"]) == 2
        assert made["ci_idea"]["approval"] is None and made["ci_idea"]["outcome"] is None
        assert made["ppap_item"]["sla_due_at"].year == 2099
        assert D.get(s, made["ci_idea"]["ticket"]["id"])["details"]["category"] == "speed"
        tid = made["a3"]["ticket"]["id"]
    with b() as s:
        with pytest.raises(StoreNotFound):
            D.get(s, tid)
        with pytest.raises(StoreNotFound):
            D.set_ppap_status(s, tid, "approved", (s.user_id, "B"))


def test_a_bad_request_is_refused_with_its_code(a):
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        with pytest.raises(StoreInvalidInput):
            make(s, p, "a3", {"problem": "x" * 1001}, by)

        def code(fn, *args, **kw):
            with pytest.raises(StoreInvalidInput) as e:
                fn(*args, **kw)
            return e.value.details["department_code"]

        assert code(make, s, p, "nope", {}, by) == "DEPARTMENT_KIND_UNKNOWN"
        assert code(make, s, p, "a3", {"problem": "x", "project_id": "not-a-uuid"}, by) == "DEPARTMENT_FIELD_INVALID"
        with pytest.raises(StoreNotFound):
            make(s, p, "a3", {"problem": "x", "project_id": str(uuid.uuid4())}, by)
        with pytest.raises(StoreNotFound):
            make(s, p, "escalation", FORMS["escalation"], by, source_ticket_id=uuid.uuid4())   # a ticket nobody can see
        p2, _, _ = world(s)
        other = tickets.create(s, p2.id, title="Elsewhere", by=by, owner=by)
        assert code(make, s, p, "escalation", FORMS["escalation"], by, source_ticket_id=other["id"]) == "DEPARTMENT_SOURCE_PLANT"
        assert code(D.set_ppap_status, s, make(s, p, "kaizen", FORMS["kaizen"], by)["ticket"]["id"], "approved", by) == "DEPARTMENT_FIELD_INVALID"
        ppap = make(s, p, "ppap_item", FORMS["ppap_item"], by)["ticket"]["id"]
        assert code(D.set_ppap_status, s, ppap, "bogus", by) == "DEPARTMENT_FIELD_INVALID"
        assert D.set_ppap_status(s, ppap, "approved", by)["details"]["status"] == "approved"
        assert code(D.decide, s, ppap, uuid.uuid4(), "approve", by) == "DEPARTMENT_NOT_APPROVABLE"
        assert code(D.idea_to_project, s, ppap, by) == "DEPARTMENT_NOT_AN_IDEA"
        with pytest.raises(StoreNotFound):
            D.idea_to_project(s, uuid.uuid4(), by)


def test_an_escalation_is_made_once_per_source_ticket_and_a_project_attaches_to_an_a3(a):
    from store import projects

    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        src = tickets.create(s, p.id, title="Slow fix", by=by, owner=by, line_id=ln.id)
        one = make(s, p, "escalation", FORMS["escalation"], by, source_ticket_id=src["id"])
        two = make(s, p, "escalation", FORMS["escalation"], by, source_ticket_id=src["id"])
        assert one["ticket"]["id"] == two["ticket"]["id"] and one["source_ticket_id"] == src["id"]
        proj = projects.create(s, ln.id, title="Scrap project", kind="improvement", owner_name="Ada", owner_id=s.user_id)
        a3 = make(s, p, "a3", {"problem": "Scrap", "project_id": str(proj.id)}, by)
        assert a3["project_id"] == proj.id and a3["outcome"]["project_id"] == proj.id


def test_the_queue_shows_own_requests_and_existing_kinds_a_page_at_a_time(a, b):
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        for i in range(3):
            make(s, p, "kaizen", {"area": f"Area {i}", "goal": "Go"}, by)
        wo = tickets.create(s, p.id, title="Fix belt", by=by, owner=by)          # an existing kind: work_order -> maintenance
        first = D.queue(s, "continuous_improvement", p.id, limit=2, now=NOW)
        assert len(first.items) == 2 and first.next_cursor
        rest = D.queue(s, "continuous_improvement", p.id, cursor=first.next_cursor, limit=2, now=NOW)
        assert len(rest.items) == 1 and rest.next_cursor is None
        assert all(i["kind_key"] == "kaizen" and i["breaches"] == 0 for i in first.items + rest.items)
        maint = D.queue(s, "maintenance", p.id, now=NOW + timedelta(days=30))
        assert [i["ticket"]["id"] for i in maint.items] == [wo["id"]]
        assert maint.items[0]["kind_key"] == "work_order" and maint.items[0]["breaches"] >= 1 and maint.items[0]["details"] == {}
        with pytest.raises(StoreNotFound):
            D.queue(s, "janitorial", p.id)
    with b() as s:
        assert D.queue(s, "continuous_improvement", p.id).items == []


def test_an_engineering_change_is_decided_by_a_team_member_never_its_requester(engine, tenants, a):
    t = tenants[0].tenant_id
    author, lead_user = member(engine, t), member(engine, t)
    with a() as s:
        p, ln, m = world(s)
        admin = (s.user_id, "Ada Admin")
        got = make(s, p, "eng_change", FORMS["eng_change"], (author, "Rae Requester"))
        tid = got["ticket"]["id"]
        quality, production = (x["team_id"] for x in got["approval"]["teams"])
        routing.save_team(s, p.id, name="Quality", team_id=quality, lead=(lead_user, "Lee Lead"))

        def code(fn, *a_, **kw):
            with pytest.raises(StoreInvalidInput) as e:
                fn(*a_, **kw)
            return e.value.details["department_code"]

        assert code(D.decide, s, tid, quality, "maybe", admin) == "DEPARTMENT_FIELD_INVALID"
        assert code(D.decide, s, tid, uuid.uuid4(), "approve", admin) == "DEPARTMENT_NOT_AN_APPROVER"
        assert code(D.decide, s, tid, quality, "reject", admin) == "DEPARTMENT_REASON_REQUIRED"
        with pytest.raises(TenantForbidden):
            D.decide(s, tid, quality, "approve", (author, "Rae Requester"))               # the requester never decides
        with pytest.raises(TenantForbidden):
            D.decide(s, tid, quality, "approve", admin)                                   # an admin cannot override a team with a lead
    with tenant_session(engine, t, lead_user) as s:
        first = D.decide(s, tid, quality, "approve", (lead_user, "Lee Lead"), comment="  fine  ")
        assert first["approval"]["state"] == "pending"
    with a() as s:
        done = D.decide(s, tid, production, "approve", admin)                              # nobody is on Production: an admin decides
        assert done["approval"]["state"] == "approved"
        with pytest.raises(StoreInvalidTransition):
            D.decide(s, tid, production, "approve", admin)


def test_a_rejected_change_closes_as_wont_fix_and_a_stranger_cannot_decide(engine, tenants, a):
    t = tenants[0].tenant_id
    author, stranger = member(engine, t), member(engine, t)
    with a() as s:
        p, ln, m = world(s)
        admin = (s.user_id, "Ada Admin")
        got = make(s, p, "eng_change", FORMS["eng_change"], (author, "Rae Requester"))
        tid, quality = got["ticket"]["id"], got["approval"]["teams"][0]["team_id"]
        done = D.decide(s, tid, quality, "reject", admin, comment="Unsafe")
        assert done["approval"]["state"] == "rejected" and done["ticket"]["status"] == "done"
        assert done["ticket"]["close_reason"] == "wont_fix"
        second = make(s, p, "eng_change", FORMS["eng_change"], (author, "Rae Requester"))
        sid, sprod = second["ticket"]["id"], second["approval"]["teams"][1]["team_id"]
        asked = D.decide(s, sid, second["approval"]["teams"][0]["team_id"], "changes", admin, comment="Redo it")
        assert asked["approval"]["state"] != "approved"
    with tenant_session(engine, t, stranger) as s2:
        with pytest.raises(TenantForbidden):
            D.decide(s2, sid, sprod, "approve", (stranger, "Stu"))


def test_an_idea_becomes_one_project_credited_to_its_author(a):
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        idea = make(s, p, "ci_idea", FORMS["ci_idea"], by)
        tid = idea["ticket"]["id"]
        with pytest.raises(StoreInvalidInput) as e:
            D.idea_to_project(s, tid, by)                                                    # no line anywhere yet
        assert e.value.details["department_code"] == "DEPARTMENT_LINE_REQUIRED"
        got = D.idea_to_project(s, tid, by, line_id=ln.id)
        assert got["project_id"] is not None and got["outcome"]["project_id"] == got["project_id"]
        assert D.idea_to_project(s, tid, by)["project_id"] == got["project_id"]               # twice does nothing
        on_line = make(s, p, "ci_idea", {"category": "safety"}, by, line_id=ln.id)
        assert D.idea_to_project(s, on_line["ticket"]["id"], by)["project_id"] is not None


def test_escalate_due_escalates_a_twice_breached_ticket_once_and_skips_restricted(a, b, monkeypatch):
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        late = tickets.create(s, p.id, title="Old job", by=by, owner=by)
        hidden = tickets.create(s, p.id, title="Secret job", by=by, owner=by, restricted=True)
        assert D.escalate_due(s, p.id, by, now=NOW) == []                                    # nothing is late yet
        made = D.escalate_due(s, p.id, by, now=NOW + timedelta(days=400))
        sources = {x["source_ticket_id"] for x in made}
        assert late["id"] in sources and hidden["id"] not in sources
        assert D.escalate_due(s, p.id, by, now=NOW + timedelta(days=400)) == []              # safe to run again
        tickets.create(s, p.id, title="Another old job", by=by, owner=by)
        tickets.create(s, p.id, title="Third old job", by=by, owner=by)
        monkeypatch.setattr(D, "MAX_ESCALATIONS_PER_RUN", 1)
        assert len(D.escalate_due(s, p.id, by, now=NOW + timedelta(days=400))) == 1      # a run is capped
    with b() as s:
        assert D.escalate_due(s, p.id, (s.user_id, "B"), now=NOW + timedelta(days=400)) == []


def stop(conn, tenant_id, line_id, machine_id, start, minutes, planned=False, reason="Jam"):
    sid = uuid.uuid4()
    conn.execute(text("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, planned, "
                      "reason_text) values (:i, :t, :l, :m, :k, :a, :b, :p, :r)"),
                 {"i": sid, "t": tenant_id, "l": line_id, "m": machine_id, "k": uuid.uuid4().hex, "a": start,
                  "b": start + timedelta(minutes=minutes), "p": planned, "r": reason})
    return sid


def test_stops_are_tagged_split_and_counted_per_department(a, b):
    with a() as s:
        p, ln, m = world(s)
        by = (s.user_id, "Ada")
        t0 = NOW - timedelta(hours=5)
        whole = stop(s.conn, s.tenant_id, ln.id, m.id, t0, 60)
        split = stop(s.conn, s.tenant_id, ln.id, m.id, t0 + timedelta(hours=2), 40)
        stop(s.conn, s.tenant_id, ln.id, m.id, t0 + timedelta(hours=3), 30, planned=True)
        s.conn.execute(text("insert into stop_split (id, tenant_id, stop_id, split_at) values (:i, :t, :s, :a)"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "s": split, "a": t0 + timedelta(hours=2, minutes=10)})
        since = NOW - timedelta(days=1)
        listed = D.stops(s, p.id, since=since)
        assert len(listed) == 3 and {x["segment"] for x in listed} == {0, 1}          # a split stop lists two parts; planned is left out
        assert all(x["department_key"] is None for x in listed)
        D.tag_stop(s, whole, "quality", by)
        D.tag_stop(s, split, "controls", by, segment=1)
        D.tag_stop(s, split, "process_engineering", by, segment=0)
        D.tag_stop(s, whole, "controls", by)
        D.tag_stop(s, whole, None, by)                                                      # clearing keeps history
        tags = {(x["stop_id"], x["segment"]): x["department_key"] for x in D.stops(s, p.id, since=since, limit=10)}
        assert tags[(whole, 0)] is None and tags[(split, 1)] == "controls" and tags[(split, 0)] == "process_engineering"
        mins = D.cause_minutes(s, p.id, since)
        assert mins["controls"] == 30.0 and mins["process_engineering"] == 10.0
        counts = D.work_counts(s, "controls", p.id, since, now=NOW)
        assert counts["cause_minutes"] == 30.0 and counts["department_key"] == "controls"
        with pytest.raises(StoreNotFound):
            D.work_counts(s, "nope", p.id, since)
        for args, kw, exc in ((("not_a_dept", by), {}, StoreInvalidInput), (("quality", by), {"segment": 2}, StoreInvalidInput),
                              (("quality", by), {"segment": 1}, StoreInvalidInput)):
            with pytest.raises(exc):
                D.tag_stop(s, whole, *args, **kw)
        with pytest.raises(StoreNotFound):
            D.tag_stop(s, uuid.uuid4(), "quality", by)
    with b() as s:
        assert D.stops(s, p.id, since=since) == []
        assert sum(D.cause_minutes(s, p.id, since).values()) == 0
        with pytest.raises(StoreNotFound):
            D.tag_stop(s, whole, "quality", (s.user_id, "B"))
