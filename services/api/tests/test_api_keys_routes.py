"""/api-keys routes: admin-only, user-only, tenant-scoped, plaintext shown once (no DB: fake repo)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
from api.core.errors import install_error_handlers
from api.core.settings import get_settings
from api.routes import api_keys as routes
from store import api_keys

TENANT_A, TENANT_B = str(uuid4()), str(uuid4())
USER_A, USER_B = str(uuid4()), str(uuid4())


class FakeKeyRepo:
    """In-memory stand-in for StoreApiKeyRepo: stores only the hash, filters by tenant like RLS."""

    def __init__(self):
        self.rows: dict[UUID, api_keys.ApiKey] = {}

    def create(self, tenant_id, user_id, name, scopes):
        key = api_keys.generate_key()
        row = api_keys.ApiKey(
            id=uuid4(), tenant_id=UUID(tenant_id), name=name, prefix=key[:8], scopes=tuple(scopes),
            created_by=UUID(user_id), created_at=datetime.now(timezone.utc), hash=api_keys.hash_key(key),
        )
        self.rows[row.id] = row
        return row, key

    def list(self, tenant_id, user_id, cursor, limit):
        mine = sorted((r for r in self.rows.values() if str(r.tenant_id) == tenant_id), key=lambda r: str(r.id))
        if cursor:
            mine = [r for r in mine if str(r.id) > cursor]
        page = mine[:limit]
        nxt = str(page[-1].id) if len(mine) > limit else None
        return SimpleNamespace(items=page, next_cursor=nxt)

    def revoke(self, tenant_id, user_id, key_id):
        row = self.rows.get(key_id)
        if row is None or str(row.tenant_id) != tenant_id:
            err = LookupError("not found")
            err.code = "STORE_NOT_FOUND"
            raise err
        from dataclasses import replace
        row = replace(row, revoked_at=row.revoked_at or datetime.now(timezone.utc))
        self.rows[key_id] = row
        return row


class FixedAuth(Authenticator):
    def __init__(self):
        super().__init__(AuthConfig(), None)
        self.principal = Principal("user", USER_A, TENANT_A, frozenset({"admin"}))

    def authenticate(self, request):
        return self.principal


@pytest.fixture
def env():
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(routes.router)
    auth, repo = FixedAuth(), FakeKeyRepo()
    app.dependency_overrides[get_authenticator] = lambda: auth
    app.dependency_overrides[routes.get_api_key_repo] = lambda: repo
    return SimpleNamespace(client=TestClient(app), auth=auth, repo=repo, app=app)


def _as(env, kind="user", user=USER_A, tenant=TENANT_A, scopes=("admin",)):
    env.auth.principal = Principal(kind, user, tenant, frozenset(scopes))


def test_create_returns_key_once_and_record(env):
    r = env.client.post("/api-keys", json={"name": "ci", "scopes": ["ingest:write", "read", "read"]})
    assert r.status_code == 201
    body = r.json()
    assert body["key"].startswith(api_keys.KEY_PREFIX)
    rec = body["record"]
    assert rec["name"] == "ci" and rec["scopes"] == ["ingest:write", "read"]
    assert rec["prefix"] == body["key"][:8] and rec["created_by"] == USER_A
    assert "hash" not in rec and "key" not in rec
    listed = env.client.get("/api-keys").json()
    assert [i["id"] for i in listed["items"]] == [rec["id"]]
    assert body["key"] not in r.text.replace(body["key"], "", 1)  # appears exactly once
    assert body["key"] not in env.client.get("/api-keys").text


def test_plaintext_never_stored_or_logged(env, caplog):
    caplog.set_level(logging.DEBUG)
    key = env.client.post("/api-keys", json={"name": "ci", "scopes": ["read"]}).json()["key"]
    (row,) = env.repo.rows.values()
    assert key not in repr(row) and row.hash == api_keys.hash_key(key)
    kid = str(row.id)
    assert env.client.delete(f"/api-keys/{kid}").status_code == 204
    assert all(key not in rec.getMessage() and key not in str(rec.__dict__) for rec in caplog.records)
    assert any(getattr(rec, "key_id", None) == kid for rec in caplog.records)


def test_requires_admin_scope(env):
    _as(env, scopes=("read", "ingest:write"))
    assert env.client.post("/api-keys", json={"name": "x", "scopes": ["read"]}).status_code == 403
    assert env.client.get("/api-keys").status_code == 403
    assert env.client.delete(f"/api-keys/{uuid4()}").status_code == 403


def test_service_principal_cannot_manage_keys_even_with_admin(env):
    _as(env, kind="service", user=None, scopes=("admin",))
    assert env.client.post("/api-keys", json={"name": "x", "scopes": ["read"]}).status_code == 403
    assert env.client.get("/api-keys").status_code == 403


def test_dev_principal_with_non_uuid_ids_is_forbidden(env):
    _as(env, user="dev-user", tenant="dev-tenant")
    assert env.client.get("/api-keys").status_code == 403


@pytest.mark.parametrize("scopes", [["admin"], ["bogus"], ["read", "write:everything"], []])
def test_unknown_or_admin_scopes_rejected(env, scopes):
    r = env.client.post("/api-keys", json={"name": "x", "scopes": scopes})
    assert r.status_code == 422
    assert env.repo.rows == {}


def test_blank_name_rejected(env):
    assert env.client.post("/api-keys", json={"name": "", "scopes": ["read"]}).status_code == 422


def test_list_is_cursor_paginated(env):
    for i in range(5):
        env.client.post("/api-keys", json={"name": f"k{i}", "scopes": ["read"]})
    seen, cursor = [], None
    while True:
        params = {"limit": 2} | ({"cursor": cursor} if cursor else {})
        page = env.client.get("/api-keys", params=params).json()
        assert len(page["items"]) <= 2
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(seen) == 5 == len(set(seen))
    assert env.client.get("/api-keys", params={"limit": 0}).status_code == 422
    assert env.client.get("/api-keys", params={"limit": 501}).status_code == 422


def test_tenant_isolation(env):
    kid = env.client.post("/api-keys", json={"name": "a", "scopes": ["read"]}).json()["record"]["id"]
    _as(env, user=USER_B, tenant=TENANT_B)
    assert env.client.get("/api-keys").json()["items"] == []
    assert env.client.delete(f"/api-keys/{kid}").status_code == 404
    assert env.repo.rows[UUID(kid)].revoked_at is None


def test_revoke_is_idempotent_and_shows_in_list(env):
    kid = env.client.post("/api-keys", json={"name": "a", "scopes": ["read"]}).json()["record"]["id"]
    assert env.client.delete(f"/api-keys/{kid}").status_code == 204
    first = env.client.get("/api-keys").json()["items"][0]["revoked_at"]
    assert first is not None
    assert env.client.delete(f"/api-keys/{kid}").status_code == 204
    assert env.client.get("/api-keys").json()["items"][0]["revoked_at"] == first


def test_revoke_unknown_and_malformed_id(env):
    assert env.client.delete(f"/api-keys/{uuid4()}").status_code == 404
    assert env.client.delete("/api-keys/not-a-uuid").status_code == 422


def test_503_when_storage_not_configured(env, monkeypatch):
    del env.app.dependency_overrides[routes.get_api_key_repo]
    monkeypatch.delenv("DATABASE_URL", raising=False)
    get_settings.cache_clear()
    try:
        assert env.client.get("/api-keys").status_code == 503
    finally:
        get_settings.cache_clear()
