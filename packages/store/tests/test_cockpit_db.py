"""Cockpit reads (brief 123) against a real Postgres with RLS. Skipped without a DB. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import cockpit as ck
from store import incidents, library, lines, machines, plants, tenant_session
from store import line_hub as hub
from store import pm_plans
from store.errors import StoreNotFound

NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
TODAY = NOW.date()


@pytest.fixture
def people(engine, tenants):
    t = tenants[0]
    out = {"owner": t.user_id}
    with engine.begin() as conn:
        for name in ("backup", "eng"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                         {"t": t.tenant_id, "u": uid})
            out[name] = uid
    return {k: (lambda u=u: tenant_session(engine, t.tenant_id, u)) for k, u in out.items()}, out


def a_line(s):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Cockpit plant {tag}")
    ln = lines.create(s, p.id, f"Filler line {tag}")
    return ln, machines.create(s, ln.id, "Filler 1"), machines.create(s, ln.id, "Capper 1")


def test_open_incidents_only_this_line_and_worst_first(a):
    with a() as s:
        ln, m1, m2 = a_line(s)
        _, other_m, _ = a_line(s)
        incidents.create(s, incidents.IncidentIn(title="Capper jam", machine_id=m2.id, severity=3, started_at=NOW))
        incidents.create(s, incidents.IncidentIn(title="Filler down", machine_id=m1.id, severity=1, started_at=NOW))
        incidents.create(s, incidents.IncidentIn(title="Elsewhere", machine_id=other_m.id, severity=1, started_at=NOW))
        done = incidents.create(s, incidents.IncidentIn(title="Fixed already", machine_id=m1.id, started_at=NOW))
        incidents.set_status(s, done.id, "resolved", fix_text="Replaced the sensor")
        got = ck.open_incidents(s, ln.id)
        assert [i.title for i in got] == ["Filler down", "Capper jam"]
        assert got[0].machine == "Filler 1" and got[0].severity == 1
        with pytest.raises(StoreNotFound):
            ck.open_incidents(s, uuid.uuid4())


def test_pm_due_uses_last_done_plus_interval_and_skips_inactive(a):
    with a() as s:
        ln, m1, m2 = a_line(s)
        mk = lambda m, title, **kw: pm_plans.create_task(s, pm_plans.TaskIn(machine_id=m.id, title=title, source="person", **kw))
        mk(m1, "Grease", interval_days=30, last_done_at=NOW - timedelta(days=37))        # due 7 days ago
        mk(m2, "Inspect", interval_days=7, last_done_at=NOW - timedelta(days=7))         # due today
        mk(m2, "Calibrate", interval_days=90, last_done_at=NOW - timedelta(days=10))     # not due
        mk(m1, "Hours only", interval_hours=500)                                         # no day interval
        mk(m1, "Suggested", interval_days=1, status="suggested", last_done_at=NOW - timedelta(days=30))
        got = ck.pm_due(s, ln.id, TODAY)
        assert [(p.title, p.due_on) for p in got] == [("Grease", TODAY - timedelta(days=7)), ("Inspect", TODAY)]
        assert got[0].machine == "Filler 1"


def test_meeting_actions_open_only_soonest_due_first(a):
    from store import shifts
    with a() as s:
        ln, _, _ = a_line(s)
        shifts.add_action(s, ln.id, shifts.MeetingActionIn(title="No date", meeting_day=TODAY))
        shifts.add_action(s, ln.id, shifts.MeetingActionIn(title="Soon", meeting_day=TODAY, due_on=TODAY + timedelta(days=1),
                                                           owner_name="Dana"))
        gone = shifts.add_action(s, ln.id, shifts.MeetingActionIn(title="Done", meeting_day=TODAY))
        shifts.update_action(s, gone.id, status="done")
        got = ck.meeting_actions(s, ln.id)
        assert [x.title for x in got] == ["Soon", "No date"] and got[0].owner_name == "Dana"


def _routed_cr(s, line_id, reviewer, **kw):
    item = hub.create_item(s, hub.WorkItemIn(kind="note", title="Note", body="1. Check it.", line_id=line_id))
    return hub.open_change_request(s, line_id, item_ids=[item.id], title=kw.pop("title", "Change"),
                                   reason="Because", author_name="Erin", reviewers=[reviewer], **kw)


def test_reviews_waiting_for_me_not_mine_not_already_reviewed(people):
    sessions, ids = people
    with sessions["owner"]() as s:
        ln, _, _ = a_line(s)
        hub.set_stewards(s, ln.id, [hub.StewardIn(user_id=ids["owner"], role="owner", display_name="Olga"),
                                    hub.StewardIn(user_id=ids["backup"], role="backup", display_name="Ben")])
    with sessions["eng"]() as s:                       # Erin writes the changes
        waiting = _routed_cr(s, ln.id, ids["owner"], title="Waiting", safety=True)
        reviewed = _routed_cr(s, ln.id, ids["owner"], title="Reviewed")
        _routed_cr(s, ln.id, ids["backup"], title="For Ben")
    with sessions["owner"]() as s:
        own = _routed_cr(s, ln.id, ids["owner"], title="Written by me")
        hub.add_review(s, reviewed.id, "comment", reviewer_name="Olga")
        got = ck.reviews_waiting(s, ln.id)
        assert [r.title for r in got] == ["Waiting"] and got[0].safety is True and own.id not in {r.id for r in got}
        assert got[0].id == waiting.id
    with sessions["backup"]() as s:
        assert [r.title for r in ck.reviews_waiting(s, ln.id)] == ["For Ben"]
    with sessions["eng"]() as s:
        assert ck.reviews_waiting(s, ln.id) == []


def test_what_changed_main_plc_and_parameters(a, engine, tenants):
    t = tenants[0]
    with a() as s:
        ln, m1, _ = a_line(s)
        v1, v2 = uuid.uuid4(), uuid.uuid4()
        c1, pid = uuid.uuid4(), uuid.uuid4()
        old = NOW - timedelta(days=30)
        for vid, h, f in ((v1, "a" * 64, "f1.L5X"), (v2, "b" * 64, "f2.L5X")):
            s.conn.execute(text("insert into plc_version (id, tenant_id, machine_id, sha256, filename) "
                                "values (:i, :t, :m, :h, :f)"), {"i": vid, "t": t.tenant_id, "m": m1.id, "h": h, "f": f})
        for cid, created in ((c1, NOW - timedelta(days=2)), (uuid.uuid4(), old)):
            s.conn.execute(text("insert into plc_change (id, tenant_id, machine_id, from_version_id, to_version_id, summary, created_at) "
                                "values (:i, :t, :m, :a, :b, cast(:s as jsonb), :c)") if cid == c1 else
                           text("insert into plc_change (id, tenant_id, machine_id, from_version_id, to_version_id, summary, created_at) "
                                "values (:i, :t, :m, :b, :a, cast(:s as jsonb), :c)"),
                           {"i": cid, "t": t.tenant_id, "m": m1.id, "a": v1, "b": v2, "s": '{"rungs_changed": 3}', "c": created})
        got = ck.plc_changes(s, ln.id, NOW - timedelta(days=7))
        assert [(c.machine, c.filename, c.summary) for c in got] == [("Filler 1", "f2.L5X", {"rungs_changed": 3})]
        s.conn.execute(text("insert into process_parameter (id, tenant_id, machine_id, name, unit) "
                            "values (:i, :t, :m, 'Fill temp', 'C')"), {"i": pid, "t": t.tenant_id, "m": m1.id})
        for title, when in (("Fill temp above limit", NOW - timedelta(days=1)), ("Old event", old)):
            s.conn.execute(text("insert into process_event (id, tenant_id, machine_id, parameter_id, kind, rule_id, title, "
                                "start_ts, end_ts, sample_count, citation) values (gen_random_uuid(), :t, :m, :p, 'out_of_spec', "
                                "'above_usl', :ti, :a, :a, 3, 'Spec limit')"),
                           {"t": t.tenant_id, "m": m1.id, "p": pid, "ti": title, "a": when})
        assert [(e.machine, e.title) for e in ck.parameter_events(s, ln.id, NOW - timedelta(days=7))] == [
            ("Filler 1", "Fill temp above limit")]
        assert ck.main_changes(s, ln.id, NOW - timedelta(days=7)) == []


def test_source_counts_and_projects_absent_returns_none(a):
    with a() as s:
        ln, m1, _ = a_line(s)
        c = ck.source_counts(s, ln.id)
        assert (c.machines, c.production_rows, c.incidents, c.pm_tasks, c.devices) == (2, 0, 0, 0, 0)
        incidents.create(s, incidents.IncidentIn(title="x", machine_id=m1.id, started_at=NOW))
        assert ck.source_counts(s, ln.id).incidents == 1
        if not ck._present(s, "project"):
            assert ck.projects(s, ln.id) is None and ck.milestones_due(s, ln.id, TODAY) is None


def test_projects_read_when_the_tables_exist(engine, a):
    with engine.begin() as conn:
        if conn.execute(text("select to_regclass('public.project')")).scalar() is not None:
            pytest.skip("brief 124 tables exist; their own tests cover them")
        conn.execute(text("create table project (id uuid primary key, line_id uuid, title text, status text, due_on date, owner_name text)"))
        conn.execute(text("create table project_milestone (id uuid primary key, project_id uuid, title text, due_on date, done_at timestamptz)"))
        conn.execute(text("grant all on project, project_milestone to authenticated, service_role"))
    try:
        with a() as s:
            ln, _, _ = a_line(s)
            p1, p2, p3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
            for pid, title, st, due in ((p1, "New fixture", "in_progress", TODAY + timedelta(days=30)),
                                        (p2, "Old retrofit", "done", None), (p3, "Idea", "idea", None)):
                s.conn.execute(text("insert into project values (:i, :l, :t, :s, :d, 'Dana')"),
                               {"i": pid, "l": ln.id, "t": title, "s": st, "d": due})
            s.conn.execute(text("insert into project_milestone values (gen_random_uuid(), :p, 'Order parts', :d, null)"),
                           {"p": p1, "d": TODAY - timedelta(days=2)})
            s.conn.execute(text("insert into project_milestone values (gen_random_uuid(), :p, 'Done one', :d, now())"),
                           {"p": p1, "d": TODAY - timedelta(days=3)})
            s.conn.execute(text("insert into project_milestone values (gen_random_uuid(), :p, 'Later', :d, null)"),
                           {"p": p1, "d": TODAY + timedelta(days=9)})
            assert [p.title for p in ck.projects(s, ln.id)] == ["New fixture", "Idea"]
            assert ck.projects(s, ln.id)[0].owner == "Dana"
            assert [(m.title, m.project) for m in ck.milestones_due(s, ln.id, TODAY)] == [("Order parts", "New fixture")]
    finally:
        with engine.begin() as conn:
            conn.execute(text("drop table project_milestone; drop table project"))


def test_another_company_sees_nothing(a, b):
    with a() as s:
        ln, _, _ = a_line(s)
    with b() as s:
        for fn in (ck.open_incidents, ck.reviews_waiting, ck.meeting_actions, ck.source_counts):
            with pytest.raises(StoreNotFound):
                fn(s, ln.id)
        with pytest.raises(StoreNotFound):
            ck.pm_due(s, ln.id, TODAY)
