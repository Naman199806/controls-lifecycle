"""store.tenant_admin against a real Postgres with RLS (brief 111). Skipped without a database.

SSO settings (admin-only writes, member reads, one tenant per domain, discovery leaks no tenant), export
requests (admin-only, guarded transitions, download through the service role, expiry), deletion requests
(7-day hold fixed by the database, one pending, cancel, service-only execution, proof of deletion), RLS
between tenants on every new table, and the audit rows the triggers write.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import service_session, tenant_session
from store import tenant_admin as ta
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.tenants import TenantForbidden


def _tenant(engine, name: str, members=(("owner",),)) -> tuple[uuid.UUID, list[uuid.UUID]]:
    """A fresh tenant with one user per role given (first is the owner)."""
    users = []
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        for (role,) in members:
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": uid, "r": role})
            users.append(uid)
    return tid, users


@pytest.fixture
def org(engine):
    """Fresh tenant: owner, admin, member."""
    name = f"Org {uuid.uuid4().hex[:8]}"
    tid, users = _tenant(engine, name, (("owner",), ("admin",), ("member",)))
    sess = lambda who=0: tenant_session(engine, tid, users[who])  # noqa: E731
    return tid, users, sess, name


@pytest.fixture
def other(engine):
    tid, users = _tenant(engine, f"Other {uuid.uuid4().hex[:8]}")
    return tid, users, (lambda: tenant_session(engine, tid, users[0]))


def _domain() -> str:
    return f"plant-{uuid.uuid4().hex[:8]}.example.com"


# ---- SSO ---------------------------------------------------------------------------------------------

def test_sso_put_get_and_member_can_read_but_not_write(org):
    _, users, sess, _ = org
    d = _domain()
    with sess(1) as s:                                   # admin
        assert ta.get_sso(s) is None
        cfg = ta.put_sso(s, provider="azure", domain=d.upper(), enforced=False)
        assert (cfg.provider, cfg.domain, cfg.enforced, cfg.updated_by) == ("azure", d, False, users[1])
        assert cfg.provider_label == "Microsoft Entra ID"
        cfg = ta.put_sso(s, provider="google", domain=d, enforced=True)
        assert (cfg.provider, cfg.enforced) == ("google", True)
    with sess(2) as s:                                   # member
        assert ta.get_sso(s).domain == d
        with pytest.raises(TenantForbidden):
            ta.put_sso(s, provider="azure", domain=d, enforced=False)
        with pytest.raises(TenantForbidden):
            ta.delete_sso(s)
    with sess(2) as s:                                   # RLS: a member's direct update matches no row
        n = s.conn.execute(text("update tenant_sso_config set enforced = false where tenant_id = :t"),
                           {"t": s.tenant_id}).rowcount
        assert n == 0
    with sess(0) as s:
        assert ta.delete_sso(s) is True
    with sess(2) as s:                                   # and a member's direct insert is refused
        with pytest.raises(DBAPIError):
            s.conn.execute(text("insert into tenant_sso_config (tenant_id, provider, domain, enforced) "
                                "values (:t, 'azure', :d, true)"), {"t": s.tenant_id, "d": _domain()})
    with sess(0) as s:
        ta.put_sso(s, provider="google", domain=d, enforced=True)
    with sess(0) as s:
        assert ta.get_sso(s).enforced is True
        assert ta.delete_sso(s) is True
        assert ta.get_sso(s) is None


def test_sso_rejects_bad_input(org):
    _, _, sess, _ = org
    with sess(0) as s:
        with pytest.raises(StoreInvalidInput):
            ta.put_sso(s, provider="okta", domain=_domain(), enforced=False)
        with pytest.raises(StoreInvalidInput):
            ta.put_sso(s, provider="google", domain="gmail.com", enforced=True)


def test_a_domain_belongs_to_one_tenant(org, other):
    _, _, sess, _ = org
    d = _domain()
    with sess(0) as s:
        ta.put_sso(s, provider="azure", domain=d, enforced=False)
    with other[2]() as s:
        with pytest.raises(StoreInvalidTransition) as e:
            ta.put_sso(s, provider="google", domain=d, enforced=False)
        assert "another organization" in e.value.message
        assert ta.get_sso(s) is None                      # the savepoint kept the session usable


def test_sso_is_invisible_to_other_tenants(org, other):
    _, _, sess, _ = org
    with sess(0) as s:
        ta.put_sso(s, provider="azure", domain=_domain(), enforced=True)
    with other[2]() as s:
        assert ta.get_sso(s) is None
        assert s.conn.execute(text("select count(*) from tenant_sso_config")).scalar_one() == 0


def test_discover_and_policy_use_the_service_role(engine, org):
    tid, _, sess, _ = org
    d = _domain()
    with sess(0) as s:
        ta.put_sso(s, provider="google", domain=d, enforced=True)
    with service_session(engine) as s:
        assert ta.discover(s, d.upper()) == ta.SsoDiscovery("google", True)
        assert ta.discover(s, "nobody.example.net") is None
        assert ta.discover(s, "not a domain") is None
        assert ta.sso_policy(s, tid) == ta.SsoPolicy("google", d, True)
        assert ta.sso_policy(s, uuid.uuid4()) is None
    with sess(2) as s:                                   # members cannot call the discovery function
        with pytest.raises(DBAPIError):
            s.conn.execute(text("select * from sso_discover(:d)"), {"d": d})


# ---- export ------------------------------------------------------------------------------------------

def test_export_lifecycle_and_download(engine, org):
    tid, users, sess, _ = org
    with sess(1) as s:
        e = ta.request_export(s)
        assert (e.status, e.requested_by, e.storage_ref) == ("pending", users[1], None)
        ref = ta.export_storage_ref(e.id)
        done = ta.complete_export(s, e.id, storage_ref=ref, size_bytes=1234, table_count=40, file_count=2)
        assert done.status == "ready" and done.expires_at - done.ready_at == ta.EXPORT_LINK_TTL
        with pytest.raises(StoreInvalidTransition):
            ta.complete_export(s, e.id, storage_ref=ref, size_bytes=1, table_count=1, file_count=0)
        with pytest.raises(StoreInvalidTransition):
            ta.fail_export(s, e.id, "late")
        assert [x.id for x in ta.list_exports(s)][0] == e.id
    with service_session(engine) as s:
        got = ta.export_for_download(s, tid, e.id)
        assert got.storage_ref == ref
        with pytest.raises(StoreNotFound):               # the link names the tenant: another one gets nothing
            ta.export_for_download(s, uuid.uuid4(), e.id)
        later = datetime.now(timezone.utc) + timedelta(days=2)
        with pytest.raises(StoreInvalidTransition):
            ta.export_for_download(s, tid, e.id, now=later)
    with sess(0) as s:
        assert ta.get_export(s, e.id).downloads == 1


def test_export_failure_and_guard(org):
    _, _, sess, _ = org
    with sess(0) as s:
        e = ta.request_export(s)
        f = ta.fail_export(s, e.id, "storage down")
        assert (f.status, f.error) == ("failed", "storage down")
    with sess(0) as s:                                   # the database refuses a failed -> ready jump
        with pytest.raises(DBAPIError):
            s.conn.execute(text("update export_request set status = 'ready', storage_ref = 'x', ready_at = now(), "
                                "expires_at = now() + interval '1 hour' where id = :i"), {"i": e.id})
    with sess(0) as s:                                   # and a link longer than 7 days
        e2 = ta.request_export(s)
        with pytest.raises(StoreInvalidInput):
            ta.complete_export(s, e2.id, storage_ref="x", size_bytes=1, table_count=1, file_count=0,
                               ttl=timedelta(days=30))


def test_export_is_admin_only_and_tenant_isolated(org, other):
    _, _, sess, _ = org
    with sess(0) as s:
        e = ta.request_export(s)
    with sess(2) as s:
        with pytest.raises(TenantForbidden):
            ta.request_export(s)
        with pytest.raises(TenantForbidden):
            ta.list_exports(s)
        assert s.conn.execute(text("select count(*) from export_request")).scalar_one() == 0   # RLS: admins only
    with other[2]() as s:
        assert ta.list_exports(s) == []
        with pytest.raises(StoreNotFound):
            ta.get_export(s, e.id)


# ---- deletion ----------------------------------------------------------------------------------------

def test_deletion_request_hold_cancel_and_one_pending(org):
    _, users, sess, name = org
    with sess(1) as s:
        with pytest.raises(StoreInvalidInput):
            ta.request_deletion(s, reason="Pilot over", confirm_name="wrong name")
        with pytest.raises(StoreInvalidInput):
            ta.request_deletion(s, reason="  ", confirm_name=name)
        d = ta.request_deletion(s, reason="Pilot over", confirm_name=name)
        assert d.status == "pending" and d.requested_by == users[1]
        assert d.hold_until - d.requested_at >= ta.DELETION_HOLD
        with pytest.raises(StoreInvalidTransition):
            ta.request_deletion(s, reason="again", confirm_name=name)
        c = ta.cancel_deletion(s, d.id)
        assert (c.status, c.cancelled_by) == ("cancelled", users[1]) and c.cancelled_at is not None
        with pytest.raises(StoreInvalidTransition):
            ta.cancel_deletion(s, d.id)
        d2 = ta.request_deletion(s, reason="Pilot over, really", confirm_name=name)
        assert [x.id for x in ta.list_deletions(s)] == [d2.id, d.id]
    with sess(2) as s:
        with pytest.raises(TenantForbidden):
            ta.request_deletion(s, reason="x", confirm_name=name)


def test_members_cannot_shorten_the_hold_or_execute(org):
    _, _, sess, name = org
    with sess(0) as s:
        d = ta.request_deletion(s, reason="Pilot over", confirm_name=name)
    with sess(0) as s:                                   # a direct insert with a short hold gets 7 days anyway
        s.conn.execute(text("update deletion_request set status = 'cancelled', cancelled_at = now() where id = :i"),
                       {"i": d.id})
        s.conn.execute(text("insert into deletion_request (id, tenant_id, requested_by, reason, requested_at, "
                            "hold_until) values (:i, :t, :u, 'x', now() - interval '30 days', now())"),
                       {"i": uuid.uuid4(), "t": s.tenant_id, "u": s.user_id})
        r = s.conn.execute(text("select requested_at, hold_until from deletion_request where status = 'pending'")).one()
        assert r.hold_until - r.requested_at >= timedelta(days=7)
        assert r.requested_at > datetime.now(timezone.utc) - timedelta(minutes=5)
    for sql in ("update deletion_request set hold_until = now() where status = 'pending'",
                "update deletion_request set status = 'executed' where status = 'pending'"):
        with sess(0) as s:
            with pytest.raises(DBAPIError):
                s.conn.execute(text(sql))


def test_execute_after_hold_deletes_everything_and_keeps_proof(engine, org, other):
    tid, users, sess, name = org
    with sess(0) as s:
        ta.put_sso(s, provider="azure", domain=_domain(), enforced=False)
        ta.request_export(s)
        d = ta.request_deletion(s, reason="Pilot over", confirm_name=name)
    with service_session(engine) as s:
        assert d.id not in [x.id for x in ta.due_deletions(s)]
        with pytest.raises(StoreInvalidTransition):
            ta.execute_deletion(s, d.id)                  # still on hold
    later = datetime.now(timezone.utc) + timedelta(days=8)
    with service_session(engine) as s:
        assert d.id in [x.id for x in ta.due_deletions(s, now=later)]
        res = ta.execute_deletion(s, d.id, now=later)
        assert res.tenant_id == tid and res.tenant_name == name
        assert res.row_counts["tenant_member"] == 3 and res.row_counts["deletion_request"] == 1
    with engine.begin() as conn:
        for t in ("tenant", "tenant_member", "tenant_sso_config", "export_request", "deletion_request", "audit_log"):
            col = "id" if t == "tenant" else "tenant_id"
            assert conn.execute(text(f"select count(*) from {t} where {col} = :t"), {"t": tid}).scalar_one() == 0, t
    with service_session(engine) as s:
        proof = ta.deletion_log(s, tid)
        assert len(proof) == 1 and proof[0]["tenant_name"] == name and proof[0]["requested_by"] == users[0]
    with other[2]() as s:                                # members never see the deletion log
        assert s.conn.execute(text("select count(*) from tenant_deletion_log")).scalar_one() == 0


def test_deletion_requests_are_tenant_isolated(org, other):
    _, _, sess, name = org
    with sess(0) as s:
        d = ta.request_deletion(s, reason="Pilot over", confirm_name=name)
    with other[2]() as s:
        assert ta.list_deletions(s) == []
        with pytest.raises(StoreNotFound):
            ta.cancel_deletion(s, d.id)


# ---- audit -------------------------------------------------------------------------------------------

def test_requests_land_in_the_audit_trail(org):
    _, users, sess, name = org
    with sess(0) as s:
        ta.put_sso(s, provider="google", domain=_domain(), enforced=True)
        e = ta.request_export(s)
        ta.fail_export(s, e.id, "x")
        d = ta.request_deletion(s, reason="Pilot over", confirm_name=name)
        ta.cancel_deletion(s, d.id)
        got = s.conn.execute(text("select action, user_id from audit_log where source = 'db' and target_table in "
                                  "('tenant_sso_config', 'export_request', 'deletion_request') order by id")).all()
    assert [g.action for g in got] == ["tenant_sso_config.created", "export_request.created", "export_request.failed",
                                       "deletion_request.created", "deletion_request.cancelled"]
    assert {g.user_id for g in got} == {users[0]}
