"""Tenant routes (brief 40): create + owner, invites, role checks, last owner, active tenant.

No database: tenants_harness.FakeTenantRepo applies store.tenants' own rules in memory.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from api.routes import tenants as routes
from store import tenants
from tenants_harness import jwt_for, make_tenant_client

OWNER, ADMIN, MEMBER, OUTSIDER = (str(uuid4()) for _ in range(4))


@pytest.fixture
def env():
    return make_tenant_client()


def _tenant_with_team(env):
    """OWNER's tenant with ADMIN and MEMBER joined by invite."""
    tid = env.call("POST", "/tenants", OWNER, json={"name": "Acme"}).json()["id"]
    for user, role in ((ADMIN, "admin"), (MEMBER, "member")):
        tok = env.call("POST", f"/tenants/{tid}/invites", OWNER, json={"email": f"{role}@acme.test", "role": role})
        assert env.call("POST", f"/invites/{tok.json()['token']}/accept", user).status_code == 200
    return tid


def test_first_sign_in_without_tenant_claim_creates_tenant_and_owner(env):
    r = env.call("POST", "/tenants", OWNER, json={"name": "  Acme Bottling "})
    assert r.status_code == 201
    body = r.json()
    assert body["name"] == "Acme Bottling" and body["role"] == "owner"
    mine = env.call("GET", "/tenants/me", OWNER).json()["items"]
    assert mine == [{"id": body["id"], "name": "Acme Bottling", "role": "owner"}]


def test_user_may_belong_to_several_tenants(env):
    a = env.call("POST", "/tenants", OWNER, json={"name": "A"}).json()["id"]
    b = env.call("POST", "/tenants", OUTSIDER, json={"name": "B"}).json()["id"]
    tok = env.call("POST", f"/tenants/{b}/invites", OUTSIDER, json={"email": "o@a.test", "role": "member"})
    env.call("POST", f"/invites/{tok.json()['token']}/accept", OWNER)
    mine = env.call("GET", "/tenants/me", OWNER).json()["items"]
    assert [(t["id"], t["role"]) for t in mine] == [(a, "owner"), (b, "member")]


def test_invite_accept_and_token_hashed_and_single_use(env):
    tid = env.call("POST", "/tenants", OWNER, json={"name": "Acme"}).json()["id"]
    r = env.call("POST", f"/tenants/{tid}/invites", OWNER, json={"email": "New@Acme.test", "role": "admin"})
    assert r.status_code == 201
    token, inv = r.json()["token"], r.json()["invite"]
    assert token.startswith("inv_") and inv["email"] == "new@acme.test" and inv["role"] == "admin"
    expires = datetime.fromisoformat(inv["expires_at"])
    assert 6.9 * 86400 < (expires - datetime.now(timezone.utc)).total_seconds() <= 7 * 86400
    assert token not in env.repo.invites and tenants.hash_token(token) in env.repo.invites
    ok = env.call("POST", f"/invites/{token}/accept", ADMIN)
    assert ok.status_code == 200 and ok.json() == {"id": tid, "name": "Acme", "role": "admin"}
    assert env.call("POST", f"/invites/{token}/accept", MEMBER).status_code == 404
    assert env.call("POST", "/invites/inv_nope/accept", MEMBER).status_code == 404
    members = env.call("GET", f"/tenants/{tid}/members", ADMIN).json()["items"]
    assert {(m["user_id"], m["role"]) for m in members} == {(OWNER, "owner"), (ADMIN, "admin")}


def test_only_owner_and_admin_manage_members(env):
    tid = _tenant_with_team(env)
    assert env.call("POST", f"/tenants/{tid}/invites", MEMBER,
                    json={"email": "x@acme.test", "role": "member"}).status_code == 403
    assert env.call("DELETE", f"/tenants/{tid}/members/{ADMIN}", MEMBER).status_code == 403
    assert env.call("POST", f"/tenants/{tid}/invites", ADMIN,
                    json={"email": "x@acme.test", "role": "member"}).status_code == 201
    assert env.call("DELETE", f"/tenants/{tid}/members/{OWNER}", ADMIN).status_code == 403
    assert env.call("DELETE", f"/tenants/{tid}/members/{MEMBER}", ADMIN).status_code == 204
    assert env.call("GET", f"/tenants/{tid}/members", MEMBER).status_code == 403  # gone


def test_invite_cannot_grant_owner_and_validates_email(env):
    tid = env.call("POST", "/tenants", OWNER, json={"name": "Acme"}).json()["id"]
    assert env.call("POST", f"/tenants/{tid}/invites", OWNER,
                    json={"email": "a@b.test", "role": "owner"}).status_code == 422
    assert env.call("POST", f"/tenants/{tid}/invites", OWNER,
                    json={"email": "not-an-email", "role": "member"}).status_code == 422


def test_member_may_leave_but_last_owner_cannot(env):
    tid = _tenant_with_team(env)
    assert env.call("DELETE", f"/tenants/{tid}/members/{MEMBER}", MEMBER).status_code == 204
    r = env.call("DELETE", f"/tenants/{tid}/members/{OWNER}", OWNER)
    assert r.status_code == 409 and OWNER in env.repo.members[tid]


def test_non_member_cannot_see_or_manage_tenant(env):
    tid = _tenant_with_team(env)
    assert env.call("GET", f"/tenants/{tid}/members", OUTSIDER).status_code == 403
    assert env.call("POST", f"/tenants/{tid}/invites", OUTSIDER,
                    json={"email": "x@acme.test", "role": "member"}).status_code == 403
    assert env.call("DELETE", f"/tenants/{tid}/members/{MEMBER}", OUTSIDER).status_code == 403


def test_active_tenant_from_claim_or_member_header(env):
    tid = _tenant_with_team(env)
    r = env.call("GET", "/tenants/active", MEMBER, headers={"X-Tenant-ID": tid})
    assert r.status_code == 200 and r.json() == {"tenant_id": tid, "role": "member", "source": "header"}
    r = env.call("GET", "/tenants/active", ADMIN, tenant=tid, headers={"X-Tenant-ID": str(uuid4())})
    assert r.json() == {"tenant_id": tid, "role": "admin", "source": "jwt"}  # claim wins
    assert env.call("GET", "/tenants/active", MEMBER).status_code == 400


def test_cross_tenant_header_rejected(env):
    mine = _tenant_with_team(env)
    other = env.call("POST", "/tenants", OUTSIDER, json={"name": "Other"}).json()["id"]
    assert env.call("GET", "/tenants/active", MEMBER, headers={"X-Tenant-ID": other}).status_code == 403
    assert env.call("GET", "/tenants/active", MEMBER, headers={"X-Tenant-ID": "garbage"}).status_code == 403
    assert env.call("GET", "/tenants/active", OUTSIDER, headers={"X-Tenant-ID": mine}).status_code == 403


def test_auth_required_and_keys_rejected(env):
    assert env.client.get("/tenants/me").status_code == 401
    bad = env.client.get("/tenants/me", headers={"Authorization": "Bearer a.b.c"})
    assert bad.status_code == 401
    expired = jwt_for(OWNER, exp=int(time.time()) - 3600)
    assert env.client.get("/tenants/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    assert env.client.get("/tenants/me", headers={"X-API-Key": "svc-key"}).status_code == 403
    assert env.call("GET", "/tenants/me", "not-a-uuid").status_code == 403


def test_store_repo_unconfigured_is_503(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setattr(routes, "get_settings", lambda: SimpleNamespace(DATABASE_URL=None))
    with pytest.raises(HTTPException) as ei:
        routes.get_tenant_repo()
    assert ei.value.status_code == 503
