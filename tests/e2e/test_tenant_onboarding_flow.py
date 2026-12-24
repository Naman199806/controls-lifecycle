"""E2E: first sign-in -> create tenant -> invite teammate -> teammate joins and picks the tenant
by X-Tenant-ID -> roles enforced -> last owner protected.

Uses the in-memory tenants stand-in from services/api/tests/tenants_harness.py (same rules as
store.tenants) so it runs without Postgres; the real store is covered by its DB tests.
"""
from __future__ import annotations

import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


def test_tenant_onboarding_end_to_end():
    from tenants_harness import make_tenant_client

    env = make_tenant_client()
    founder, engineer, stranger = str(uuid4()), str(uuid4()), str(uuid4())

    # First sign-in: JWT without a tenant claim still reaches the onboarding routes.
    assert env.call("GET", "/tenants/me", founder).json() == {"items": []}
    t = env.call("POST", "/tenants", founder, json={"name": "Bottling Co"}).json()
    assert t["role"] == "owner"

    inv = env.call("POST", f"/tenants/{t['id']}/invites", founder,
                   json={"email": "engineer@bottling.test", "role": "member"}).json()
    joined = env.call("POST", f"/invites/{inv['token']}/accept", engineer).json()
    assert joined == {"id": t["id"], "name": "Bottling Co", "role": "member"}

    active = env.call("GET", "/tenants/active", engineer, headers={"X-Tenant-ID": t["id"]}).json()
    assert active == {"tenant_id": t["id"], "role": "member", "source": "header"}
    assert env.call("GET", "/tenants/active", stranger, headers={"X-Tenant-ID": t["id"]}).status_code == 403

    assert env.call("POST", f"/tenants/{t['id']}/invites", engineer,
                    json={"email": "x@bottling.test", "role": "member"}).status_code == 403
    assert env.call("DELETE", f"/tenants/{t['id']}/members/{founder}", founder).status_code == 409
    assert env.call("DELETE", f"/tenants/{t['id']}/members/{engineer}", founder).status_code == 204
    members = env.call("GET", f"/tenants/{t['id']}/members", founder).json()["items"]
    assert [(m["user_id"], m["role"]) for m in members] == [(founder, "owner")]

    # Brief 330: an invite says the job and line, the person lands with both, and removal counts on the next request.
    line = str(uuid4())
    env.repo.lines.add(line)
    operator = str(uuid4())
    inv = env.call("POST", f"/tenants/{t['id']}/invites", founder,
                   json={"email": "operator@bottling.test", "job": "operator", "line_id": line}).json()
    joined = env.call("POST", f"/invites/{inv['token']}/accept", operator, json={"name": "Sample Operator"}).json()
    assert (joined["job"], joined["line_id"]) == ("operator", line)
    named = env.call("GET", f"/tenants/{t['id']}/members", operator).json()["items"]
    assert "Sample Operator" in [m["name"] for m in named]
    assert env.call("DELETE", f"/tenants/{t['id']}/members/{operator}", founder).status_code == 204
    assert env.call("GET", f"/tenants/{t['id']}/members", operator).status_code == 403
