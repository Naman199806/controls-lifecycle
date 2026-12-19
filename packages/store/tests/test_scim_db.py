"""Brief 276: SCIM deprovisioning rows (tenant_access_revocation). Needs Postgres (STORE_TEST_DATABASE_URL)."""
import uuid

import pytest
from sqlalchemy import text
from store import scim, service_session
from store.errors import StoreInvalidTransition


@pytest.fixture
def people(engine, tenants):
    t = tenants[0]
    ann, bob = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("alter table auth.users add column if not exists email text"))   # real Supabase has it
        c.execute(text("grant select on auth.users to service_role"))
        for u, role, mail in ((ann, "member", f"ann-{ann.hex[:6]}@plant.example.com"),
                              (bob, "owner", f"bob-{bob.hex[:6]}@plant.example.com")):
            c.execute(text("insert into auth.users (id, email) values (:u, :m)"), {"u": u, "m": mail})
            c.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                      {"t": t.tenant_id, "u": u, "r": role})
    yield t, ann, bob
    with engine.begin() as c:
        c.execute(text("delete from tenant_access_revocation where tenant_id = :t"), {"t": t.tenant_id})
        c.execute(text("delete from tenant_member where user_id in (:a, :b)"), {"a": ann, "b": bob})


def test_deactivate_and_reactivate(engine, people):
    t, ann, _ = people
    with service_session(engine) as s:
        assert scim.is_active(s, t.tenant_id, ann)
        assert scim.deactivate(s, t.tenant_id, ann) and scim.deactivate(s, t.tenant_id, ann)   # idempotent
        assert not scim.is_active(s, t.tenant_id, ann)
        assert scim.get(s, t.tenant_id, ann).active is False
        assert scim.reactivate(s, t.tenant_id, ann) and scim.is_active(s, t.tenant_id, ann)


def test_unknown_person_and_other_tenant(engine, people, tenants):
    t, ann, _ = people
    with service_session(engine) as s:
        assert scim.deactivate(s, t.tenant_id, uuid.uuid4()) is False
        assert scim.deactivate(s, tenants[1].tenant_id, ann) is False       # ann is not in tenant B
        assert scim.is_active(s, tenants[1].tenant_id, ann) is False


def test_last_active_owner_cannot_be_deprovisioned(engine, people, tenants):
    t, _, bob = people
    # tenants[0] has its original owner plus bob: deprovisioning bob is fine, then the original owner is the last
    with service_session(engine) as s:
        assert scim.deactivate(s, t.tenant_id, bob)
        with pytest.raises(StoreInvalidTransition):
            scim.deactivate(s, t.tenant_id, t.user_id)
        assert scim.is_active(s, t.tenant_id, t.user_id)


def test_find_by_email_and_member_sessions_cannot_read_the_list(engine, people, a):
    t, ann, _ = people
    with service_session(engine) as s:
        email = scim.get(s, t.tenant_id, ann).email
        assert [u.user_id for u in scim.find_by_email(s, t.tenant_id, email.upper())] == [ann]
        scim.deactivate(s, t.tenant_id, ann)
    with a() as s:                                   # RLS on, no policy: a member sees nothing
        assert s.conn.execute(text("select count(*) from tenant_access_revocation")).scalar_one() == 0
