"""Personas and line ownership (brief 104) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import lines, plants, tenant_session
from store import personas as ps
from store.errors import StoreInvalidInput, StoreNotFound
from store.tenants import TenantForbidden


def a_line(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Persona plant {tag}")
    return lines.create(s, p.id, f"Line {tag}")


def add_member(engine, tenant_id, role="member"):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                     {"t": tenant_id, "u": uid, "r": role})
    return uid


@pytest.fixture
def member(engine, tenants):
    """A plain member of tenant A: ``uid, open_session``."""
    t = tenants[0]
    uid = add_member(engine, t.tenant_id)
    return uid, (lambda: tenant_session(engine, t.tenant_id, uid))


def test_profile_defaults_from_tenant_role_until_chosen(a, member):
    uid, as_member = member
    with a() as s:
        me = ps.get_profile(s)
        assert (me.persona, me.persona_source, me.tenant_role) == ("manager", "default", "owner")
        other = ps.get_profile(s, uid)
        assert (other.persona, other.persona_source, other.tenant_role) == ("engineer", "default", "member")
    with as_member() as s:
        got = ps.set_profile(s, uid, persona="maintenance")
        assert (got.persona, got.persona_source) == ("maintenance", "chosen")
    with a() as s:
        assert ps.get_profile(s, uid).persona == "maintenance"
        ps.reset_profile(s, uid)
        assert ps.get_profile(s, uid).persona_source == "default"


def test_home_line_and_line_ownership(a, member):
    uid, as_member = member
    with a() as s:
        l1, l2 = a_line(s), a_line(s)
        assert ps.get_profile(s, uid).home_line_id is None
        ps.assign_line(s, l2.id, uid, "owner")
        ps.assign_line(s, l1.id, uid, "member")
        prof = ps.get_profile(s, uid)
        assert prof.home_line_id == l2.id and prof.chosen_home_line_id is None       # first owned line
        assert {(x.line_id, x.role) for x in prof.lines} == {(l1.id, "member"), (l2.id, "owner")}
        ps.assign_line(s, l1.id, uid, "owner")                                        # upsert changes the role
        assert {x.role for x in ps.list_line_people(s, l1.id)} == {"owner"}
        with pytest.raises(StoreInvalidInput):
            ps.assign_line(s, l1.id, uid, "boss")
        with pytest.raises(StoreNotFound):
            ps.assign_line(s, l1.id, uuid.uuid4(), "owner")                          # not a member
    with as_member() as s:
        got = ps.set_profile(s, uid, home_line_id=l1.id)
        assert got.home_line_id == l1.id and got.chosen_home_line_id == l1.id
        assert got.persona == "engineer"                                              # persona untouched
        with pytest.raises(StoreNotFound):
            ps.set_profile(s, uid, home_line_id=uuid.uuid4())
    with a() as s:
        ps.unassign_line(s, l2.id, uid)
        assert [x.line_id for x in ps.lines_for(s, uid)] == [l1.id]
        with pytest.raises(StoreNotFound):
            ps.unassign_line(s, l2.id, uid)


def test_members_cannot_change_others_or_assign_lines(a, member, engine, tenants):
    uid, as_member = member
    with a() as s:
        ln = a_line(s)
    owner = tenants[0].user_id
    with as_member() as s:
        with pytest.raises(TenantForbidden):
            ps.set_profile(s, owner, persona="maintenance")
        with pytest.raises(TenantForbidden):
            ps.assign_line(s, ln.id, uid, "owner")
    # RLS says the same, even if the store check were skipped.
    with pytest.raises(Exception):      # a member cannot confirm their own claim...
        with as_member() as s:
            s.conn.execute(text("insert into line_owner (tenant_id, line_id, user_id, role, confirmed) "
                                "values (:t, :l, :u, 'owner', true)"), {"t": tenants[0].tenant_id, "l": ln.id, "u": uid})
    with pytest.raises(Exception):      # ...nor claim a line for someone else
        with as_member() as s:
            s.conn.execute(text("insert into line_owner (tenant_id, line_id, user_id, role) values (:t, :l, :u, 'owner')"),
                           {"t": tenants[0].tenant_id, "l": ln.id, "u": owner})
    with pytest.raises(Exception):
        with as_member() as s:
            s.conn.execute(text("insert into member_profile (tenant_id, user_id, persona) values (:t, :u, 'manager')"),
                           {"t": tenants[0].tenant_id, "u": owner})


def test_list_profiles_covers_every_member(a, member):
    uid, _ = member
    with a() as s:
        ln = a_line(s)
        ps.assign_line(s, ln.id, uid, "owner")
        ps.set_profile(s, uid, persona="maintenance")
        got = {p.user_id: p for p in ps.list_profiles(s)}
        assert got[uid].persona == "maintenance" and got[uid].home_line_id == ln.id
        assert any(p.tenant_role == "owner" and p.persona == "manager" for p in got.values())


def test_tenant_isolation(a, b, member):
    uid, _ = member
    with a() as s:
        ln = a_line(s)
        ps.assign_line(s, ln.id, uid, "owner")
        ps.set_profile(s, uid, persona="maintenance")
    with b() as s:
        assert s.conn.execute(text("select count(*) from member_profile where user_id = :u"), {"u": uid}).scalar() == 0
        assert s.conn.execute(text("select count(*) from line_owner where user_id = :u"), {"u": uid}).scalar() == 0
        with pytest.raises(StoreNotFound):
            ps.get_profile(s, uid)                         # not a member of B
        with pytest.raises(StoreNotFound):
            ps.list_line_people(s, ln.id)                  # A's line is invisible to B
        with pytest.raises(StoreNotFound):
            ps.set_profile(s, s.user_id, home_line_id=ln.id)


def test_engineers_pick_their_own_lines_and_admins_confirm(a, member):
    uid, as_member = member
    with a() as s:
        l1, l2, l3 = a_line(s), a_line(s), a_line(s)
    with as_member() as s:
        got = ps.set_my_lines(s, [l1.id, l2.id, l1.id])
        assert [(x.line_id, x.role, x.confirmed) for x in got] == [(l1.id, "owner", False), (l2.id, "owner", False)]
        assert ps.get_profile(s).home_line_id == l1.id
        with pytest.raises(StoreNotFound):
            ps.set_my_lines(s, [uuid.uuid4()])
    with a() as s:
        ps.assign_line(s, l2.id, uid, "owner")                                   # the admin confirms l2
        assert {x.line_id: x.confirmed for x in ps.lines_for(s, uid)} == {l1.id: False, l2.id: True}
    with as_member() as s:
        got = ps.set_my_lines(s, [l2.id, l3.id])                                  # drop l1, add l3, keep l2 confirmed
        assert {x.line_id: x.confirmed for x in got} == {l2.id: True, l3.id: False}
