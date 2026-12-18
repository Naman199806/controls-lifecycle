"""Coverage for store.manager_views against a real database: 1:1 notes, opt-in, project and ticket reads, the real Readers."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from store import lines, machines, manager_views as mv
from store import org, plants, tenant_session, tickets
from store.errors import StoreInvalidInput, StoreInvalidTransition


@pytest.fixture(autouse=True)
def _clean_events(engine):
    """@mentions emit notification events; another test counts them, so leave none behind."""
    yield
    with engine.begin() as conn:
        conn.execute(text("delete from notification_event"))


def _tag():
    return uuid.uuid4().hex[:6]


def _user(engine, tenants, name="Member", role="member"):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                     {"t": tenants[0].tenant_id, "u": uid, "r": role})
    return uid


def test_one_on_one_notes_and_conflicts(engine, tenants, a, b):
    leader, report, outsider = _user(engine, tenants), _user(engine, tenants), _user(engine, tenants)
    L, R = str(leader), str(report)
    T = tenants[0].tenant_id
    with tenant_session(engine, T, leader) as s:
        empty = mv.get_one_on_one(s, L, R)
        assert empty.notes == "" and empty.updated_at is None
        saved = mv.save_notes(s, L, R, "First", None)
        assert saved.notes == "First" and saved.updated_at is not None
    with tenant_session(engine, T, report) as s:                          # either of the two may write
        again = mv.save_notes(s, L, R, "Second", saved.updated_at)
        assert again.notes == "Second"
        with pytest.raises(StoreInvalidTransition):                       # stale: someone wrote since
            mv.save_notes(s, L, R, "Lost", saved.updated_at)
        with pytest.raises(StoreInvalidTransition):                       # a row exists, so "new" is stale too
            mv.save_notes(s, L, R, "Lost", None)
        with pytest.raises(StoreInvalidInput):
            mv.save_notes(s, L, R, "x" * (mv.MAX_NOTES + 1), None)
        mine = mv.notes_about_me(s)
        assert [n.leader_id for n in mine] == [L] and mine[0].notes == "Second"
    with tenant_session(engine, T, leader) as s:
        met = mv.mark_met(s, L, R)
        assert met.last_met_at is not None and met.notes == "Second"
    with tenant_session(engine, T, outsider) as s:                        # a third person sees nothing and cannot write
        assert mv.get_one_on_one(s, L, R).notes == ""
        assert mv.notes_about_me(s) == []
        with pytest.raises(ProgrammingError) as e:
            mv.save_notes(s, L, R, "mine", None)
        assert "row-level security" in str(e.value)
    with b() as s:                                                        # cross-tenant
        assert mv.get_one_on_one(s, L, R).notes == ""
        assert mv.notes_about_me(s) == []


def test_weekly_note_opt_in(engine, tenants, a, b, svc):
    other = _user(engine, tenants)
    with a() as s:
        assert mv.weekly_note_on(s) is False
        mv.set_weekly_note(s, True)
        mv.set_weekly_note(s, True)
        assert mv.weekly_note_on(s)
    with tenant_session(engine, tenants[0].tenant_id, other) as s:
        assert mv.weekly_note_on(s) is False
    with b() as s:
        assert mv.weekly_note_on(s) is False
    with svc() as ss:
        assert mv.weekly_note_users(ss, tenants[0].tenant_id) == [tenants[0].user_id]
        assert mv.weekly_note_users(ss, tenants[1].tenant_id) == []
    with a() as s:
        mv.set_weekly_note(s, False)
        assert not mv.weekly_note_on(s)


def test_projects_and_tickets_reads(engine, tenants, a, b):
    owner = _user(engine, tenants)
    helper = _user(engine, tenants)
    with a() as s:
        p = plants.create(s, f"MV {_tag()}")
        ln = lines.create(s, p.id, "L1")
        pid, pid2 = uuid.uuid4(), uuid.uuid4()
        for i, status in ((pid, "in_progress"), (pid2, "dropped")):
            s.conn.execute(text("insert into project (id, tenant_id, line_id, title, kind, status, owner_name, owner_id, kpi, result) "
                                "values (:i, :t, :l, :ti, 'retrofit', :st, 'O', :o, 'oee', cast(:r as jsonb))"),
                           {"i": i, "t": s.tenant_id, "l": ln.id, "ti": f"Proj {status}", "st": status, "o": owner,
                            "r": None if status == "dropped" else '{"minutes_saved_per_day": 10}'})
        calls = []
        facts = mv.projects_of(s, [str(owner)], lambda result, cost, dt: (calls.append(result) or ("saves 10 min", 10.0, 500.0)))
        assert [f.title for f in facts] == ["Proj in_progress"] and facts[0].result_label == "saves 10 min" and calls
        assert facts[0].minutes_per_day == 10.0 and facts[0].health is None
        assert mv.projects_of(s, [], lambda *a: (None, None, None)) == []
        t1 = tickets.create(s, p.id, title="mine", by=(owner, "O"), owner=(owner, "O"), line_id=ln.id)
        t2 = tickets.create(s, p.id, title="assigned", by=(owner, "O"), owner=(tenants[0].user_id, "Admin"),
                            assignees=[(helper, "H")])
        tickets.create(s, p.id, title="secret", by=(owner, "O"), owner=(owner, "O"), restricted=True)
        got = mv.tickets_of(s, [str(owner), str(helper)])
        assert {t.title for t in got} == {"mine", "assigned"}
        assigned = next(t for t in got if t.title == "assigned")
        assert assigned.assignee_ids == [str(helper)] and assigned.line_id is None
        assert mv.tickets_of(s, []) == []
    with b() as s:
        assert mv.projects_of(s, [str(owner)], lambda *a: (None, None, None)) == []
        assert mv.tickets_of(s, [str(owner)]) == []


def test_real_readers_over_the_org_chart(engine, tenants, a, b):
    boss, rep = _user(engine, tenants), _user(engine, tenants)
    with a() as s:
        pb = org.create_position(s, title="Manager", level="manager", department="production", user_id=str(boss), name="Mgr")
        org.create_position(s, title="Op", department="maintenance", user_id=str(rep), reports_to_position_id=pb)
        r = mv.Readers(s, kpi_def=lambda k: None, result_facts=lambda *a: (None, None, None))
        assert r.subtree(str(boss)) == [str(rep)] and r.subtree(str(boss), direct_only=True) == [str(rep)]
        assert r.department_of(str(rep)).key == "maintenance" and r.manager_of(str(rep)) == str(boss)
        assert r.position_of(str(boss)).title == "Manager"
        assert r.dotted_into(str(boss)) == []
        assert len(r.departments()) >= 8
        assert {str(boss), str(rep)} <= set(r.members())
        assert r.name_of(str(boss)) == "Mgr"
        assert r.name_of(str(uuid.UUID(int=99))).startswith("Member ")
        assert r.is_company_viewer(str(boss)) is False and r.is_company_viewer(str(tenants[0].user_id)) is True
        assert r.goals_for(str(boss)) == [] and r.checkins(uuid.uuid4()) == []
        assert r.department_goals("d", str(boss)) == []
        assert r.kpis_for(str(boss)) == [] and r.kpi_series("oee", "line", uuid.uuid4()) == []
        assert r.projects_of([str(boss)]) == [] and r.tickets_of([str(boss)]) == []
    with b() as s:
        rb = mv.Readers(s, kpi_def=lambda k: None, result_facts=lambda *a: (None, None, None))
        assert rb.subtree(str(boss)) == [] and rb.tickets_of([str(boss)]) == []


def test_readers_without_the_chart_and_without_org_fallbacks(engine, tenants, a, monkeypatch):
    with a() as s:
        monkeypatch.setattr(mv, "_module", lambda name: None)
        with pytest.raises(mv.NotReady):
            mv.Readers(s, kpi_def=lambda k: None, result_facts=lambda *a: (None, None, None))
        plain = NS(subtree=lambda u, direct_only=False: ["x"], department_of=lambda u: NS(id="d", key="k"))
        r = mv.Readers(s, kpi_def=lambda k: None, result_facts=lambda *a: (None, None, None), org=plain)
        assert r.departments()[0].id == "d" and r.dotted_into("u") == []
        assert r.is_company_viewer("someone-else") is False
        assert r.is_company_viewer(str(s.user_id)) is True                  # the tenant's own admin
        assert r.name_of("abcdef") == "Member cdef"
        assert r.department_of("not-a-uuid").id == "d"                        # plain ids pass through
        pairs = NS(dotted_into=lambda u: [("p", NS(target_kind="line", target_id="1"))], subtree=lambda u, direct_only=False: [])
        assert mv.Readers(s, kpi_def=lambda k: None, result_facts=lambda *a: (None, None, None), org=pairs).dotted_into("u")[0][0] == "p"


def test_module_loader_reraises_other_import_errors(monkeypatch):
    import importlib

    def boom(name):
        raise ModuleNotFoundError("deeper", name="not_store_missing")
    monkeypatch.setattr(importlib, "import_module", boom)
    with pytest.raises(ModuleNotFoundError):
        mv._module("org")
    monkeypatch.setattr(importlib, "import_module", lambda name: (_ for _ in ()).throw(ModuleNotFoundError("x", name=name)))
    assert mv._module("org") is None
