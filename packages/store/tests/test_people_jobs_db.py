"""Brief 330 against a real Postgres: names and emails, job invites, job changes. Sample data only."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import StoreNotFound, personas, tenant_session, tenants


@pytest.fixture(scope="module")
def auth_columns(engine):
    """Supabase's auth.users has these; the test shim has only the id."""
    with engine.begin() as conn:
        conn.execute(text("alter table auth.users add column if not exists email text"))
        conn.execute(text("alter table auth.users add column if not exists raw_user_meta_data jsonb"))


def _user(engine, email=None, name=None) -> uuid.UUID:
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id, email, raw_user_meta_data) values (:u, :e, "
                          "case when cast(:n as text) is null then null else jsonb_build_object('full_name', cast(:n as text)) end)"),
                     {"u": uid, "e": email, "n": name})
    return uid


def _line(engine, tenant_id) -> uuid.UUID:
    plant, line = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into plant (id, tenant_id, name) values (:i, :t, 'Sample plant')"), {"i": plant, "t": tenant_id})
        conn.execute(text("insert into line (id, tenant_id, plant_id, name) values (:i, :t, :p, 'Sample line')"),
                     {"i": line, "t": tenant_id, "p": plant})
    return line


def _company(engine, svc):
    owner = _user(engine, "owner@sample.test", "Olive Owner")
    with svc() as s:
        t = tenants.create(s, "Sample Co", owner)
    return t.id, owner, _line(engine, t.id)


def _members(svc, tid, actor):
    with svc() as s:
        return {m.user_id: m for m in tenants.list_members(s, tid, actor).items}


def test_accept_sets_job_line_and_profile_in_one_step(engine, svc, auth_columns):
    tid, owner, line = _company(engine, svc)
    joiner = _user(engine, "op@sample.test")
    with svc() as s:
        _, token = tenants.create_invite(s, tid, owner, "op@sample.test", "member", job="operator", line_id=line)
    with svc() as s:
        got = tenants.accept_invite(s, token, joiner, name="  Opal Operator ")
    assert (got.job, got.line_id) == ("operator", line)
    with engine.connect() as conn:
        p = conn.execute(text("select persona, job, home_line_id from member_profile where user_id = :u"), {"u": joiner}).one()
        o = conn.execute(text("select role, confirmed from line_owner where user_id = :u and line_id = :l"),
                         {"u": joiner, "l": line}).one()
        m = conn.execute(text("select role, display_name from line_member where user_id = :u and line_id = :l"),
                         {"u": joiner, "l": line}).one()
    assert tuple(p) == ("maintenance", "operator", line)
    assert tuple(o) == ("member", True)
    assert tuple(m) == ("operator", "Opal Operator")
    me = _members(svc, tid, owner)[joiner]
    assert (me.name, me.email, me.job, me.line_id) == ("Opal Operator", "op@sample.test", "operator", line)


def test_members_see_names_and_only_managers_see_emails(engine, svc, auth_columns):
    tid, owner, _ = _company(engine, svc)
    joiner = _user(engine, "quiet@sample.test")
    with svc() as s:
        _, token = tenants.create_invite(s, tid, owner, "quiet@sample.test", "member")
        tenants.accept_invite(s, token, joiner)
    seen = _members(svc, tid, joiner)
    assert seen[owner].name == "Olive Owner" and seen[owner].email is None
    assert seen[joiner].email == "quiet@sample.test"          # your own
    assert seen[joiner].name is None                          # never made up from the address
    assert _members(svc, tid, owner)[joiner].email == "quiet@sample.test"


def test_a_job_for_another_companys_line_is_refused(engine, svc, auth_columns):
    tid, owner, _ = _company(engine, svc)
    _, _, foreign = _company(engine, svc)
    with svc() as s, pytest.raises(StoreNotFound):
        tenants.create_invite(s, tid, owner, "x@sample.test", "member", job="operator", line_id=foreign)


def test_pending_invites_resend_replaces_and_revoke_kills_the_link(engine, svc, auth_columns):
    tid, owner, line = _company(engine, svc)
    with svc() as s:
        _, first = tenants.create_invite(s, tid, owner, "late@sample.test", "member", job="technician", line_id=line)
        inv, second = tenants.create_invite(s, tid, owner, "late@sample.test", "member", job="technician", line_id=line)
    with svc() as s:
        assert [i.id for i in tenants.list_invites(s, tid, owner).items] == [inv.id]
    with svc() as s, pytest.raises(StoreNotFound):
        tenants.accept_invite(s, first, _user(engine))
    with svc() as s:
        tenants.revoke_invite(s, tid, owner, inv.id)
    with svc() as s, pytest.raises(StoreNotFound):
        tenants.accept_invite(s, second, _user(engine))
    with svc() as s:
        assert tenants.list_invites(s, tid, owner).items == []


def test_only_managers_list_invites_or_change_jobs(engine, svc, auth_columns):
    tid, owner, line = _company(engine, svc)
    joiner = _user(engine, "t@sample.test")
    with svc() as s:
        _, token = tenants.create_invite(s, tid, owner, "t@sample.test", "member", job="technician", line_id=line)
        tenants.accept_invite(s, token, joiner)
    with svc() as s:
        with pytest.raises(tenants.TenantForbidden):
            tenants.list_invites(s, tid, joiner)
        with pytest.raises(tenants.TenantForbidden):
            tenants.update_member(s, tid, joiner, joiner, job="manager")
        tenants.update_member(s, tid, joiner, joiner, name="Tess Tech")      # your own name is yours
    with svc() as s:
        tenants.update_member(s, tid, owner, joiner, job="supervisor")
    changed = _members(svc, tid, owner)[joiner]
    assert (changed.job, changed.line_id, changed.name) == ("supervisor", line, "Tess Tech")
    with engine.connect() as conn:
        assert conn.execute(text("select role from line_member where user_id = :u"), {"u": joiner}).scalar() == "engineer"


def test_an_existing_member_who_opens_a_job_link_keeps_their_job(engine, svc, auth_columns):
    tid, owner, line = _company(engine, svc)
    with svc() as s:
        _, token = tenants.create_invite(s, tid, owner, "o2@sample.test", "member", job="operator", line_id=line)
        got = tenants.accept_invite(s, token, owner)
    assert got.role == "owner" and got.job is None


def test_changing_a_view_never_changes_the_job(engine, svc, auth_columns):
    tid, owner, line = _company(engine, svc)
    joiner = _user(engine)
    with svc() as s:
        _, token = tenants.create_invite(s, tid, owner, "p@sample.test", "member", job="operator", line_id=line)
        tenants.accept_invite(s, token, joiner)
    with tenant_session(engine, tid, joiner) as s:
        mine = personas.set_profile(s, joiner, persona="engineer")
        assert (mine.job, mine.operator_home) == ("operator", False)
    with tenant_session(engine, tid, owner) as s:
        assert personas.set_profile(s, joiner, persona="maintenance").operator_home
        assert personas.set_profile(s, joiner, persona="quality").job == "operator"


def test_contacts_are_for_the_service_role_only():
    """The function reads auth.users as the migration owner, so nobody signed in may call it."""
    from pathlib import Path

    sql = (Path(__file__).resolve().parents[3] / "db" / "migrations" / "0330_people_jobs.sql").read_text(encoding="utf-8")
    for who in ("public", "anon", "authenticated"):
        assert f"revoke all on function member_contacts(uuid) from {who}" in sql
