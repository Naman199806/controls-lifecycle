"""Admin creates an API key, a client uses it on a scoped route, admin revokes it, the key stops working.

No database: one in-memory fake plays both the store repo (routes) and the lookup repo (StoreKeyStore).
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

TENANT, USER = str(uuid4()), str(uuid4())


class SharedFakeKeys:
    def __init__(self, api_keys):
        self.m = api_keys
        self.KEY_PREFIX = api_keys.KEY_PREFIX
        self.hash_key = api_keys.hash_key
        self.rows = {}

    # route repo
    def create(self, tenant_id, user_id, name, scopes, line_ids=None):
        key = self.m.generate_key()
        row = self.m.ApiKey(
            id=uuid4(), tenant_id=UUID(tenant_id), name=name, prefix=key[:8], scopes=tuple(scopes),
            created_by=UUID(user_id), created_at=datetime.now(timezone.utc), hash=self.hash_key(key),
            line_ids=None if line_ids is None else tuple(line_ids),
        )
        self.rows[row.id] = row
        return row, key

    def list(self, tenant_id, user_id, cursor, limit):
        items = [r for r in self.rows.values() if str(r.tenant_id) == tenant_id][:limit]
        return SimpleNamespace(items=items, next_cursor=None)

    def sent_lines(self, tenant_id, user_id, key_ids):
        return {}

    def revoke(self, tenant_id, user_id, key_id):
        row = replace(self.rows[key_id], revoked_at=datetime.now(timezone.utc))
        self.rows[key_id] = row
        return row

    # lookup repo
    def lookup_by_hash(self, s, digest):
        return next((r for r in self.rows.values() if r.hash == digest), None)

    def touch_last_used(self, s, key_id):
        return True


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.delenv("REDIS_URL", raising=False)
    from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
    from api.core.auth_store_keys import StoreKeyStore
    from api.main import app
    from api.routes import api_keys as routes
    from jobqueue.status import MemoryJobStore, set_store
    from store import api_keys

    set_store(MemoryJobStore())
    from api.routes import jobs

    monkeypatch.setattr(jobs, "_note_job", lambda principal, job_id: None)    # no database here
    monkeypatch.setattr(jobs, "_sent_by", lambda principal, job_id: True)
    if not any(getattr(r, "path", "") == "/api-keys" for r in app.routes):
        app.include_router(routes.router)
    fake = SharedFakeKeys(api_keys)

    @contextmanager
    def session():
        yield object()

    class AdminOrKey(Authenticator):
        def authenticate(self, request):
            if request.headers.get("x-api-key"):
                return super().authenticate(request)
            return Principal("user", USER, TENANT, frozenset({"admin"}))

    auth = AdminOrKey(AuthConfig(), StoreKeyStore(session, repo=fake))
    app.dependency_overrides[get_authenticator] = lambda: auth
    app.dependency_overrides[routes.get_api_key_repo] = lambda: fake
    try:
        yield SimpleNamespace(client=TestClient(app), fake=fake)
    finally:
        app.dependency_overrides.pop(get_authenticator, None)
        app.dependency_overrides.pop(routes.get_api_key_repo, None)


def test_create_use_revoke(env):
    c = env.client
    made = c.post("/api-keys", json={"name": "ci", "scopes": ["jobs:read"], "line_ids": [str(uuid4())]})
    assert made.status_code == 201
    key, kid = made.json()["key"], made.json()["record"]["id"]
    assert all(key not in repr(r) for r in env.fake.rows.values())

    # the key authenticates and its scope is enough for a jobs:read route (unknown job -> 404, not 401/403)
    assert c.get(f"/jobs/{uuid4()}", headers={"X-API-Key": key}).status_code == 404

    # a key without the scope is forbidden there
    other = c.post("/api-keys", json={"name": "ingest", "scopes": ["ingest:write"],
                                       "line_ids": [str(uuid4())]}).json()["key"]
    assert c.get(f"/jobs/{uuid4()}", headers={"X-API-Key": other}).status_code == 403

    # a made-up key is rejected
    assert c.get(f"/jobs/{uuid4()}", headers={"X-API-Key": "rk_live_" + "x" * 32}).status_code == 401

    assert c.delete(f"/api-keys/{kid}").status_code == 204
    assert c.get(f"/jobs/{uuid4()}", headers={"X-API-Key": key}).status_code == 401
    listed = c.get("/api-keys").json()["items"]
    assert next(i for i in listed if i["id"] == kid)["revoked_at"] is not None
