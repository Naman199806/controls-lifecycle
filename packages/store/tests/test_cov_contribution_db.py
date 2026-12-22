"""Coverage for store.contribution over a real Postgres: the company switch (admin only), the two notes, the access log,
the facts about one person (tickets, projects, ideas, changes, PPAP, fixes, crew, goals) and tenant isolation."""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import audit, contribution as C
from store import department_work as D
from store import incidents, lines, machines, plants, tenant_session, tickets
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


def test_the_switch_is_off_until_an_admin_sets_it(engine):
    with engine.begin() as conn:
        t = conn.execute(text("insert into tenant (name) values ('Switch co') returning id")).scalar_one()
        u = conn.execute(text("insert into tenant (name) values ('Other switch co') returning id")).scalar_one()
    boss, plain, stranger = member(engine, t, "owner"), member(engine, t), member(engine, u, "owner")
    with tenant_session(engine, t, plain) as s:
        assert not C.is_admin(s) and C.get_mode(s) == "off"
        with pytest.raises(TenantForbidden):
            C.set_mode(s, "chain")
    with tenant_session(engine, t, boss) as s:
        assert C.is_admin(s)
        assert C.set_mode(s, "direct_reports") == "direct_reports"
        assert C.set_mode(s, "chain") == "chain"                       # the upsert replaces
        assert C.get_mode(s) == "chain"
    with tenant_session(engine, t, plain) as s:
        assert C.get_mode(s) == "chain"                                # anyone in the company reads it
    with tenant_session(engine, u, stranger) as s:
        assert C.get_mode(s) == "off"                                  # the other company's switch is its own row


def test_notes_keep_one_per_side_per_period_and_the_log_lists_views(engine, tenants, a, b):
    t = tenants[0].tenant_id
    person = member(engine, t)
    with a() as s:
        C.save_note(s, person, "2026", "person", "My year", "Pat Person")
        C.save_note(s, person, "2026", "person", "My better year", "Pat Person")      # replaced
        C.save_note(s, person, "2026", "manager", "Solid", "x" * 200)                  # the author is cut to 120
        C.save_note(s, person, "2026-Q1", "manager", "", "")                           # empty text is not returned
        got = C.notes(s, person, "2026")
        assert got["person"]["text"] == "My better year" and got["manager"]["author"] == "x" * 120
        assert C.notes(s, person, "2026-Q1") == {}
        audit.record(s, "contribution.viewed", source="app", target_table=C.TARGET, target_id=str(person))
        audit.record(s, "contribution.exported", source="app", target_table=C.TARGET, target_id=str(person))
        audit.record(s, "other.thing", source="app", target_table=C.TARGET, target_id=str(person))
        log = C.access_log(s, person)
        assert {r.action for r in log} == {"contribution.exported", "contribution.viewed"}
        assert len(C.access_log(s, person, limit=1)) == 1
    with b() as s:
        assert C.notes(s, person, "2026") == {} and C.access_log(s, person) == []


def test_lines_and_production_and_line_quality(a, b):
    from store import connections

    with a() as s:
        p = plants.create(s, f"Contribution plant {tag()}")
        ln = lines.create(s, p.id, f"Line {tag()}")
        got = C.lines(s)
        assert got[str(ln.id)].plant_id == str(p.id)
        assert C.production(s, date(2020, 1, 1), date(2020, 1, 2)) == ([], [])
        end = NOW.date()
        assert C.line_quality(s, str(ln.id), end, NOW) is None                         # no live connection: nothing to judge
        c = connections.create(s, ln.id, "mes_rest", "MES")
        s.conn.execute(text("update connection set status = 'on' where id = :i"), {"i": c.id})
        q = C.line_quality(s, str(ln.id), end, NOW)
        assert q is not None and q.end <= NOW and q.start == q.end - timedelta(days=7)
        later = C.line_quality(s, str(ln.id), end - timedelta(days=30), NOW)
        assert later.end < NOW                                                          # never past the period's last day
    with b() as s:
        assert str(ln.id) not in C.lines(s)
        assert C.line_quality(s, str(ln.id), end, NOW) is None


def test_the_facts_of_one_person_and_nobody_elses(engine, tenants, a, b):
    t = tenants[0].tenant_id
    person, other = member(engine, t), member(engine, t)
    with a() as s:
        admin = (s.user_id, "Ada Admin")
        me = (person, "Pat Person")
        p = plants.create(s, f"Facts plant {tag()}")
        ln = lines.create(s, p.id, f"Facts line {tag()}")
        m = machines.create(s, ln.id, f"Facts machine {tag()}")
        # tickets: one closed (owner), one assigned open, one restricted (never shown), one someone else's
        done = tickets.create(s, p.id, title="Closed job", by=admin, owner=me, line_id=ln.id)
        tickets.set_status(s, done["id"], me, "in_progress")
        tickets.set_status(s, done["id"], me, "done", close_reason="fixed")
        tickets.create(s, p.id, title="Assigned job", by=admin, owner=admin, assignees=[me], labels=["PM"])
        tickets.create(s, p.id, title="Hidden job", by=admin, owner=me, restricted=True)
        tickets.create(s, p.id, title="Not mine", by=admin, owner=(other, "Olly Other"))
        # a project led by the person with a proven result, and a dropped one
        from store import projects
        proj = projects.create(s, ln.id, title="Proven project", kind="improvement", owner_name="Pat", owner_id=person)
        s.conn.execute(text("update project set status = 'done', completed_on = :d, result = cast(:r as jsonb) where id = :i"),
                       {"d": NOW.date(), "i": proj.id, "r": json.dumps({"downtime": {
                           "status": "ok", "recovered_minutes_per_month": 120, "dollars_per_month": 900,
                           "cost": {"basis": "plant"}, "repeat_stops_before": 6, "repeat_stops_after": 1}})})
        gone = projects.create(s, ln.id, title="Dropped project", kind="improvement", owner_name="Pat", owner_id=person)
        s.conn.execute(text("update project set status = 'dropped' where id = :i"), {"i": gone.id})
        # department requests: an idea that became a project, an engineering change, a PPAP item
        idea = D.create(s, p.id, "ci_idea", {"category": "speed", "idea": "Magnet"}, me, line_id=ln.id)
        D.idea_to_project(s, idea["ticket"]["id"], me)
        D.create(s, p.id, "ci_idea", {"category": "other"}, me, line_id=ln.id)         # not yet a project: not counted
        D.create(s, p.id, "eng_change", {"what": "Sensor", "why": "Jams", "affected": "Filler"}, me)
        D.create(s, p.id, "ppap_item", {"element": "PFMEA", "due_on": "2099-02-01", "status": "not_started"}, admin, owner=me)
        # a change request the person raised and one they checked
        for ref, raised, checked in (("MOC-9001", me[0], None), ("MOC-9002", s.user_id, person)):
            s.conn.execute(text(
                "insert into moc_request (id, tenant_id, line_id, ref, kind, title, reason, status, requested_by, requester_name, submitted_at, "
                "rollback_plan, machine_ids, verified_by, verified_at) values (:i, :t, :l, :r, 'plc', 'Change it', 'Because', 'review', :u, 'Req', "
                "now(), 'undo', array[cast(:m as uuid)], :v, :va)"),
                {"i": uuid.uuid4(), "t": s.tenant_id, "l": ln.id, "r": ref, "u": raised, "v": checked, "m": m.id,
                 "va": NOW if checked else None})
        s.conn.execute(text("insert into moc_request (id, tenant_id, line_id, ref, kind, title, reason, status, requested_by, "
                            "requester_name) values (:i, :t, :l, 'MOC-9003', 'plc', 'Draft', 'x', 'draft', :u, 'Req')"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "l": ln.id, "u": person})
        # a confirmed fix
        inc = incidents.create(s, incidents.IncidentIn(title="Jam", machine_id=m.id))
        s.conn.execute(text("insert into job_summary (id, tenant_id, incident_id, status, origin, draft_text, text, confirmed_by, "
                            "confirmed_by_name, confirmed_at) values (:i, :t, :inc, 'confirmed', 'rules', 'd', 't', :u, 'Pat', now())"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "inc": inc.id, "u": person})
        # the skills matrix: the person and a crewmate on one line
        sk, sp1, sp2 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        s.conn.execute(text("insert into skill (id, tenant_id, line_id, key, name, kind, machine_id) values (:i, :t, :l, 'm1', 'Filler', 'machine', :m)"),
                       {"i": sk, "t": s.tenant_id, "l": ln.id, "m": m.id})
        for pid, who, nm in ((sp1, person, "Pat"), (sp2, None, "Crew mate")):
            s.conn.execute(text("insert into skill_person (id, tenant_id, line_id, name, user_id) values (:i, :t, :l, :n, :u)"),
                           {"i": pid, "t": s.tenant_id, "l": ln.id, "n": nm, "u": who})
            s.conn.execute(text("insert into person_skill (id, tenant_id, person_id, skill_id, level, confirmed_by) values (:i, :t, :p, :s, 3, :u)"),
                           {"i": uuid.uuid4(), "t": s.tenant_id, "p": pid, "s": sk, "u": s.user_id})
        # goals: a person goal read from a check-in, and someone else's goal
        period = uuid.uuid4()
        s.conn.execute(text("insert into goal_period (id, tenant_id, name, starts_on, ends_on) values (:i, :t, :n, :a, :b)"),
                       {"i": period, "t": s.tenant_id, "n": f"P{tag()}", "a": NOW.date() - timedelta(days=60), "b": NOW.date() + timedelta(days=60)})
        goals = {}
        for who, key in ((person, "mine"), (other, "theirs"), (person, "kpi"), (person, "proj")):
            gid = goals[key] = uuid.uuid4()
            s.conn.execute(text(
                "insert into goal (id, tenant_id, kpi_key, owner_kind, owner_id, target, baseline, due, status, title, direction, period_id, "
                "person_id, person_name, agreement, proposed_by, start_on, project_id) values (:i, :t, :k, 'person', :w, 90, 70, :d, 'on_track', :ti, 'up', :p, "
                ":w, 'X', 'accepted', :u, :st, :pj)"),
                {"i": gid, "t": s.tenant_id, "k": "oee" if key == "kpi" else None, "pj": proj.id if key == "proj" else None, "w": who, "d": NOW.date() + timedelta(days=30),
                 "ti": f"Goal {key}", "p": period, "u": s.user_id, "st": NOW.date() - timedelta(days=30)})
        s.conn.execute(text("insert into goal_checkin (id, tenant_id, goal_id, period_start, health, note, value, author_id, author_name) "
                            "values (:i, :t, :g, :ps, 'on_track', 'ok', 82, :u, 'Pat')"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "g": goals["mine"], "ps": NOW.date() - timedelta(days=7), "u": person})
        s.conn.execute(text("insert into kpi_value (tenant_id, kpi_key, owner_kind, owner_id, grain, period_start, value, status, coverage_pct) "
                            "values (:t, 'oee', 'person', :o, 'week', :d, 88, 'live', 100)"),
                       {"t": s.tenant_id, "o": person, "d": NOW.date() - timedelta(days=14)})
        f = C.facts(s, person)
        other_f = C.facts(s, other)
        titles = {x.title for x in f["tickets"]}
        assert {"Closed job", "Assigned job"} <= titles and "Hidden job" not in titles and "Not mine" not in titles
        closed = next(x for x in f["tickets"] if x.title == "Closed job")
        assert closed.closed_on is not None and closed.line_id == str(ln.id)
        assert {x.title for x in f["projects"]} >= {"Proven project"} and "Dropped project" not in {x.title for x in f["projects"]}
        proven = next(x for x in f["projects"] if x.title == "Proven project")
        assert proven.led and proven.minutes_per_month == 120 and (proven.repeat_before, proven.repeat_after) == (6, 1)
        assert len(f["ideas"]) == 1 and len(f["ppap"]) == 1 and f["ppap"][0].status == "not_started"
        assert {c.role for c in f["eng_changes"]} == {"raised", "checked"} and len(f["eng_changes"]) == 3
        assert len(f["fixes"]) == 1 and f["fixes"][0].title == "Jam"
        assert {(c.person_key, c.mine) for c in f["crew"]} == {(str(sp1), True), (str(sp2), False)}
        assert {g.title for g in f["goals"]} == {"Goal mine", "Goal kpi", "Goal proj"}
        mine = next(g for g in f["goals"] if g.title == "Goal mine")
        assert mine.value == 82.0 and len(mine.checkins) == 1
        kpi_goal = next(g for g in f["goals"] if g.title == "Goal kpi")
        assert kpi_goal.value == 88.0                                                  # the KPI's own value wins
        assert next(g for g in f["goals"] if g.title == "Goal proj").value == 1.0      # a finished project is 100%
        assert other_f["projects"] == [] and other_f["fixes"] == [] and other_f["ppap"] == [] and other_f["crew"] == []
        assert [g.title for g in other_f["goals"]] == ["Goal theirs"]
        pid = proj.id
    with b() as s:
        nothing = C.facts(s, person)
        assert all(v == [] for v in nothing.values())
        assert pid not in [x.id for x in nothing["projects"]]
