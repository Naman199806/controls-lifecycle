"""StoreKeyStore: persistent keys through the core.auth KeyStore protocol (no DB: fake repo)."""
from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from api.core.auth import AuthConfig, Authenticator, KeyStore, get_authenticator
from api.core.auth_store_keys import StoreKeyStore
from store import api_keys

TENANT = uuid4()


class FakeRepo:
    """Same surface as store.api_keys for lookup; records what reached the 'database'."""

    KEY_PREFIX = api_keys.KEY_PREFIX
    hash_key = staticmethod(api_keys.hash_key)

    def __init__(self):
        self.rows: dict[str, api_keys.ApiKey] = {}
        self.seen_args: list = []
        self.touched: list = []

    def add(self, scopes=("ingest:write",), revoked=False) -> tuple[api_keys.ApiKey, str]:
        key = api_keys.generate_key()
        row = api_keys.ApiKey(
            id=uuid4(), tenant_id=TENANT, name="ci", prefix=key[:8], scopes=tuple(scopes),
            created_by=uuid4(), created_at=datetime.now(timezone.utc),
            revoked_at=datetime.now(timezone.utc) if revoked else None, hash=api_keys.hash_key(key),
        )
        self.rows[row.hash] = row
        return row, key

    def lookup_by_hash(self, s, h):
        self.seen_args.append(h)
        return self.rows.get(h)

    def touch_last_used(self, s, key_id):
        self.touched.append(key_id)
        return True


@contextmanager
def _session():
    yield SimpleNamespace()


def _store():
    repo = FakeRepo()
    return StoreKeyStore(_session, repo=repo), repo


def test_implements_keystore_protocol():
    store, _ = _store()
    assert isinstance(store, KeyStore)


def test_valid_key_returns_record_and_touches():
    store, repo = _store()
    row, key = repo.add(scopes=("ingest:write", "jobs:read"))
    rec = store.lookup(key)
    assert rec is not None
    assert rec.tenant_id == str(TENANT)
    assert rec.scopes == frozenset({"ingest:write", "jobs:read"})
    assert repo.touched == [row.id]


def test_only_hash_reaches_repo_and_key_never_logged(caplog):
    store, repo = _store()
    _, key = repo.add()
    with caplog.at_level(logging.DEBUG):
        store.lookup(key)
        store.lookup(key + "x")
    assert key not in repo.seen_args and api_keys.hash_key(key) in repo.seen_args
    assert key not in caplog.text


def test_revoked_key_rejected():
    store, repo = _store()
    row, key = repo.add(revoked=True)
    assert store.lookup(key) is None
    assert repo.touched == []


def test_unknown_empty_and_foreign_prefix_rejected():
    store, repo = _store()
    assert store.lookup("") is None
    assert store.lookup("rk_live_nope") is None
    assert store.lookup("secret") is None  # legacy env keys are not this store's business
    assert repo.seen_args == [api_keys.hash_key("rk_live_nope")]


def test_hash_mismatch_rejected():
    store, repo = _store()
    row, key = repo.add()
    repo.rows[row.hash] = replace(row, hash="0" * 64)
    assert store.lookup(key) is None


def _app(store):
    from fastapi import Depends, FastAPI

    from api.deps import require

    app = FastAPI()

    @app.get("/w", dependencies=[Depends(require("ingest:write"))])
    def w():
        return {"ok": True}

    @app.get("/r", dependencies=[Depends(require("rules:read"))])
    def r():
        return {"ok": True}

    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(), store)
    return TestClient(app, raise_server_exceptions=False)


def test_scopes_enforced_and_revocation_through_authenticator():
    store, repo = _store()
    row, key = repo.add(scopes=("ingest:write",))
    c = _app(store)
    assert c.get("/w", headers={"X-API-Key": key}).status_code == 200
    assert c.get("/r", headers={"X-API-Key": key}).status_code == 403
    repo.rows[row.hash] = replace(row, revoked_at=datetime.now(timezone.utc))
    assert c.get("/w", headers={"X-API-Key": key}).status_code == 401
