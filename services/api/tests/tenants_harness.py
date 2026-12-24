"""In-memory stand-in for store.tenants (brief 40), shared by the API tests and tests/e2e.

FakeTenantRepo applies store.tenants' own rules (validate_*, can_manage, check_removal,
hash_token), so behaviour matches StoreTenantRepo without a database.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
from api.core.errors import install_error_handlers
from api.routes import tenants as routes
from store import tenants

SECRET = "test-secret-tenants"


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def jwt_for(sub: str, tenant: str | None = None, **extra) -> str:
    meta = {"tenant_id": tenant} if tenant else {}
    claims = {"sub": sub, "aud": "authenticated", "exp": int(time.time()) + 300, "app_metadata": meta, **extra}
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps(claims).encode())
    sig = hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(sig)}"


class FakeTenantRepo:
    def __init__(self):
        self.names: dict[str, str] = {}
        self.members: dict[str, dict[str, str]] = {}
        self.invites: dict[str, dict] = {}  # token hash -> invite
        self.people: dict[str, tuple] = {}  # user id -> (name, email), as sign-in would know them
        self.jobs: dict[str, tuple] = {}    # user id -> (job, line id)
        self.lines: set[str] = set()

    def create(self, name, owner):
        n = tenants.validate_name(name)
        tid = str(uuid4())
        self.names[tid] = n
        self.members[tid] = {owner: "owner"}
        return tenants.Tenant(id=UUID(tid), name=n)

    def list_for_user(self, user_id):
        return [tenants.Membership(UUID(t), self.names[t], m[user_id])
                for t, m in sorted(self.members.items(), key=lambda kv: self.names[kv[0]]) if user_id in m]

    def get_role(self, tenant_id, user_id):
        return self.members.get(tenant_id, {}).get(user_id)

    def _manager(self, tenant_id, actor, what):
        role = self.get_role(tenant_id, actor)
        if role is None or not tenants.can_manage(role):
            raise tenants.TenantForbidden(f"Only owners and admins {what}")

    def list_members(self, tenant_id, actor, cursor, limit):
        if self.get_role(tenant_id, actor) is None:
            raise tenants.TenantForbidden("Not a member of this tenant")
        mine = tenants.can_manage(self.get_role(tenant_id, actor))
        items = []
        for u, r in sorted(self.members[tenant_id].items()):
            name, email = tenants.visible_contact(*self.people.get(u, (None, None)), manager=mine or u == actor)
            job, line = self.jobs.get(u, (None, None))
            items.append(tenants.Member(UUID(u), r, name, email, job, line))
        return SimpleNamespace(items=items[:limit], next_cursor=None)

    def create_invite(self, tenant_id, actor, email, role, job=None, line_id=None):
        self._manager(tenant_id, actor, "invite members")
        e, r = tenants.validate_invite(email, role)
        if job is not None:
            tenants.job_setup(job)
        if line_id is not None and line_id not in self.lines:
            raise tenants.StoreNotFound("Line not found")
        token = tenants.new_token()
        inv = tenants.Invite(id=uuid4(), tenant_id=UUID(tenant_id), email=e, role=r,
                             expires_at=tenants.invite_expiry(datetime.now(timezone.utc)),
                             job=job, line_id=UUID(line_id) if line_id else None)
        self.invites[tenants.hash_token(token)] = {"invite": inv, "used": False}
        return inv, token

    def list_invites(self, tenant_id, actor, cursor, limit):
        self._manager(tenant_id, actor, "see invites")
        items = [v["invite"] for v in self.invites.values() if not v["used"] and str(v["invite"].tenant_id) == tenant_id]
        return SimpleNamespace(items=items[:limit], next_cursor=None)

    def revoke_invite(self, tenant_id, actor, invite_id):
        self._manager(tenant_id, actor, "cancel invites")
        for key, v in list(self.invites.items()):
            if str(v["invite"].id) == invite_id and str(v["invite"].tenant_id) == tenant_id:
                del self.invites[key]
                return
        raise tenants.StoreNotFound("Invite not found")

    def accept_invite(self, token, user_id, name=None):
        row = self.invites.get(tenants.hash_token(token))
        if row is None or row["used"] or row["invite"].expires_at <= datetime.now(timezone.utc):
            raise tenants.StoreNotFound("Invite not found or expired")
        row["used"] = True
        inv = row["invite"]
        tid = str(inv.tenant_id)
        joined = user_id not in self.members[tid]
        self.members[tid].setdefault(user_id, inv.role)
        if tenants.clean_name(name):
            self.people[user_id] = (tenants.clean_name(name), self.people.get(user_id, (None, inv.email))[1])
        if joined and inv.job:
            self.jobs[user_id] = (inv.job, inv.line_id)
        job, line = self.jobs.get(user_id, (None, None)) if joined else (None, None)
        return tenants.Membership(UUID(tid), self.names[tid], self.members[tid][user_id], job, line)

    def update_member(self, tenant_id, actor, user_id, job=None, line_id=None, name=None):
        if actor != user_id or job is not None or line_id is not None:
            self._manager(tenant_id, actor, "change jobs")
        if tenants.clean_name(name):
            self.people[user_id] = (tenants.clean_name(name), self.people.get(user_id, (None, None))[1])
        if job is not None:
            tenants.job_setup(job)
            self.jobs[user_id] = (job, line_id)

    def remove_member(self, tenant_id, actor, user_id):
        m = self.members.get(tenant_id, {})
        owners = sum(1 for r in m.values() if r == "owner")
        tenants.check_removal(m.get(actor), m.get(user_id), owner_count=owners, self_removal=(actor == user_id))
        del m[user_id]



def make_tenant_client():
    """(client, repo, call). call(method, path, user, tenant=None, headers=None, **kw) signs a JWT."""
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(routes.router)
    keys = InMemoryKeyStore()
    keys.add("svc-key", ApiKeyRecord(tenant_id=str(uuid4()), scopes=frozenset({"admin"})))
    authn = Authenticator(AuthConfig(app_env="prod", jwt_secret=SECRET), keys)
    repo = FakeTenantRepo()
    app.dependency_overrides[get_authenticator] = lambda: authn
    app.dependency_overrides[routes.get_tenant_repo] = lambda: repo
    client = TestClient(app)

    def call(method, path, user, tenant=None, headers=None, **kw):
        h = {"Authorization": f"Bearer {jwt_for(user, tenant)}", **(headers or {})}
        return client.request(method, path, headers=h, **kw)

    return SimpleNamespace(client=client, repo=repo, call=call)
