"""Coverage for store.access over a real Postgres: facts about the caller, admin-only widenings, the grant cap,
audit rows, the Request access ticket, and that another company sees none of it."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import access, org, plants, tenant_session
from store.errors import StoreInvalidInput, StoreNotFound
from store.tenants import TenantForbidden


def member(engine, tenant_id, role="member"):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                     {"t": tenant_id, "u": uid, "r": role})
    return uid


def new_tenant(engine, name):
    with engine.begin() as conn:
        return conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()


def test_facts_for_an_admin_with_no_org_chart_and_for_a_report(engine, tenants):
    t = new_tenant(engine, "Access facts co")
    boss, rep = member(engine, t, "owner"), member(engine, t)
    with tenant_session(engine, t, boss) as s:
        f = access.facts(s)
        assert (f.user_id, f.department, f.level) == (str(boss), None, None)
        assert f.persona == "manager"                                    # an owner reads as a manager until a profile says otherwise
        assert f.admin and not f.org_configured and not f.has_reports and f.contribution_off
        assert f.visible_people is None                                    # admins see everyone
        boss_seat = org.create_position(s, title="Plant manager", level="manager", department="production", user_id=str(boss), name="Boss")
        org.create_position(s, title="Operator", department="maintenance", user_id=str(rep), name="Rep", reports_to_position_id=boss_seat)
        s.conn.execute(text("insert into member_profile (tenant_id, user_id, persona) values (:t, :u, 'manager')"), {"t": t, "u": boss})
    with tenant_session(engine, t, rep) as s:
        f = access.facts(s)
        assert (f.department, f.level) == ("maintenance", "individual")
        assert f.org_configured and not f.admin and not f.has_reports
        assert f.visible_people == (str(rep),)                              # a report sees only themselves
    with tenant_session(engine, t, boss) as s:
        s.conn.execute(text("insert into contribution_setting (tenant_id, mode) values (:t, 'chain')"), {"t": t})
        f = access.facts(s)
        assert f.has_reports and f.persona == "manager" and not f.contribution_off and f.department == "production"


def test_facts_for_someone_with_no_membership_has_no_persona(engine):
    t = new_tenant(engine, "Access stranger co")
    member(engine, t, "owner")
    with tenant_session(engine, t, uuid.uuid4()) as s:
        f = access.facts(s)
        assert f.persona is None and not f.admin


def test_department_key_by_key_or_by_id(a):
    with a() as s:
        assert access.department_key(s, "quality") == "quality"
        some = org.departments(s)[0]
        assert access.department_key(s, some.id) == some.key
        assert access.department_key(s, "no-such-thing") is None
        chart = org.load(s)
        assert access.department_key(s, some.id, chart) == some.key
        assert access.department_key(s, "zzz", chart) is None


def test_grants_are_admin_only_audited_and_removable(engine, tenants, b):
    t = new_tenant(engine, "Access grants co")
    boss, plain = member(engine, t, "owner"), member(engine, t)
    k = f"pg{uuid.uuid4().hex[:8]}"
    g = access.Grant(k, "quality", None, "open")
    with tenant_session(engine, t, plain) as s:
        with pytest.raises(TenantForbidden):
            access.add_grant(s, g)
        with pytest.raises(TenantForbidden):
            access.remove_grant(s, k, "quality", None)
    with tenant_session(engine, t, boss) as s:
        access.add_grant(s, g)
        access.add_grant(s, access.Grant(k, "quality", None, "read-only"))      # same cell: replaced, not duplicated
        access.add_grant(s, access.Grant(k, "quality", "lead", "open"))
        assert access.grants(s) == [access.Grant(k, "quality", None, "read-only"),
                                    access.Grant(k, "quality", "lead", "open")]
        acts = [r.action for r in s.conn.execute(text("select action from audit_log where target_table = 'access_grant' order by id")).all()]
        assert acts == ["access.widened"] * 3
        access.remove_grant(s, k, "quality", "lead")
        with pytest.raises(StoreNotFound):
            access.remove_grant(s, k, "quality", "lead")
        assert [x.level for x in access.grants(s)] == [None]
        assert s.conn.execute(text("select count(*) from audit_log where action = 'access.widening_removed'")).scalar_one() == 1
    with plain_session(engine, t, plain) as s:
        assert len(access.grants(s)) == 1                                              # anyone in the company reads them
    with b() as s:
        assert all(g.page_key != k for g in access.grants(s))


def plain_session(engine, t, u):
    return tenant_session(engine, t, u)


def test_the_grant_cap_refuses_a_new_cell_but_still_updates_an_old_one(engine, monkeypatch):
    t = new_tenant(engine, "Access cap co")
    boss = member(engine, t, "owner")
    monkeypatch.setattr(access, "MAX_GRANTS", 2)
    with tenant_session(engine, t, boss) as s:
        access.add_grant(s, access.Grant("a", "quality", None, "open"))
        access.add_grant(s, access.Grant("b", "quality", None, "open"))
        with pytest.raises(StoreInvalidInput):
            access.add_grant(s, access.Grant("c", "quality", None, "open"))
        access.add_grant(s, access.Grant("a", "quality", None, "read-only"))
        assert len(access.grants(s)) == 2


def test_admins_are_owners_first_and_named(engine):
    t = new_tenant(engine, "Access admins co")
    adm, own = member(engine, t, "admin"), member(engine, t, "owner")
    member(engine, t)
    with tenant_session(engine, t, own) as s:
        got = access.admins(s)
        assert [u for u, _ in got] == [str(own), str(adm)]
        assert all(name == "your plant admin" for _, name in got)
        org.upsert_person(s, user_id=str(own), name="  Olga Owner ")
        assert access.admins(s)[0] == (str(own), "Olga Owner")


def test_request_access_makes_one_ticket_and_asking_again_returns_it(engine):
    t = new_tenant(engine, "Access request co")
    boss, plain = member(engine, t, "owner"), member(engine, t)
    with tenant_session(engine, t, plain) as s:
        with pytest.raises(StoreInvalidInput):                                      # an admin exists, but there is no plant yet
            access.request_access(s, label="Spares", your_name="Pat")
    with tenant_session(engine, t, boss) as s:
        plants.create(s, "Request plant")
    with tenant_session(engine, t, plain) as s:
        first = access.request_access(s, label="Spares", your_name="  Pat  ")
        assert first["already"] is False and first["number"] >= 1
        again = access.request_access(s, label="Spares", your_name="Pat")
        assert again["already"] is True and again["ticket_id"] == first["ticket_id"]
        other = access.request_access(s, label="Costs", your_name="")
        assert other["ticket_id"] != first["ticket_id"]


def test_request_access_needs_an_admin(engine):
    t = new_tenant(engine, "Access no admin co")
    only = member(engine, t)
    with tenant_session(engine, t, only) as s:
        with pytest.raises(StoreInvalidInput):
            access.request_access(s, label="Spares", your_name="Pat")
