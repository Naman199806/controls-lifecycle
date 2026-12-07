"""api_key repository against a real Postgres with RLS. Skipped when no database is available.

The shared conftest loads migrations 0001-0003; this module applies 0004 on top.
"""
from __future__ import annotations

import logging
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from store import StoreNotFound, service_session
from store import api_keys

MIGRATION = Path(__file__).resolve().parents[3] / "db" / "migrations" / "0004_api_keys.sql"
GRANTS = """
grant all on all tables in schema public to authenticated, service_role;
"""


@pytest.fixture(scope="module", autouse=True)
def _api_key_table(engine):
    with engine.begin() as conn:
        if conn.execute(text("select to_regclass('public.api_key')")).scalar() is None:
            raw = conn.connection.driver_connection
            raw.execute(MIGRATION.read_text(encoding="utf-8"))
            raw.execute(GRANTS)


def test_create_returns_plaintext_once_and_stores_only_hash(a, engine, caplog):
    caplog.set_level(logging.DEBUG)
    with a() as s:
        rec, key = api_keys.create(s, "ci", ["ingest:write", "jobs:read"])
    assert key.startswith("rk_live_") and rec.prefix == key[:8]
    assert rec.scopes == ("ingest:write", "jobs:read")
    with engine.connect() as conn:
        dump = conn.execute(text("select row_to_json(k)::text from api_key k where id = :i"), {"i": rec.id}).scalar()
    assert key not in dump
    assert api_keys.hash_key(key) in dump
    assert key not in caplog.text
    with a() as s:
        assert all(k.id != rec.id or not hasattr(k, "key") for k in api_keys.list(s).items)


def test_list_and_tenant_isolation(a, b):
    with a() as s:
        rec, _ = api_keys.create(s, "a-only", ["read"])
    with b() as s:
        assert rec.id not in {k.id for k in api_keys.list(s, limit=200).items}
        with pytest.raises(StoreNotFound):
            api_keys.get(s, rec.id)
        with pytest.raises(StoreNotFound):
            api_keys.revoke(s, rec.id)
    with a() as s:
        assert rec.id in {k.id for k in api_keys.list(s, limit=200).items}
        assert api_keys.get(s, rec.id).revoked_at is None


def test_cannot_insert_for_other_tenant(a, tenants):
    with pytest.raises(Exception):
        with a() as s:
            s.conn.execute(text(
                "insert into api_key (tenant_id, name, prefix, hash) values (:t, 'x', 'rk_live_', :h)"),
                {"t": tenants[1].tenant_id, "h": "0" * 64})


def test_list_paginates(a):
    with a() as s:
        for i in range(3):
            api_keys.create(s, f"p{i}", ["read"])
        first = api_keys.list(s, limit=2)
        assert len(first.items) == 2 and first.next_cursor
        second = api_keys.list(s, cursor=first.next_cursor, limit=2)
        assert not {k.id for k in first.items} & {k.id for k in second.items}


def test_revoke_is_idempotent_and_visible_to_lookup(a, svc):
    with a() as s:
        rec, key = api_keys.create(s, "rev", ["read"])
        r1 = api_keys.revoke(s, rec.id)
    with a() as s:
        r2 = api_keys.revoke(s, rec.id)
    assert r1.revoked_at is not None and r2.revoked_at == r1.revoked_at
    with svc() as s:
        found = api_keys.lookup_by_hash(s, api_keys.hash_key(key))
    assert found is not None and found.revoked


def test_lookup_by_hash_is_service_only(a, b, svc):
    with a() as s:
        rec, key = api_keys.create(s, "svc", ["read"])
    h = api_keys.hash_key(key)
    with svc() as s:
        found = api_keys.lookup_by_hash(s, h)
        assert found.id == rec.id and found.tenant_id == rec.tenant_id
        assert api_keys.lookup_by_hash(s, api_keys.hash_key("rk_live_nope")) is None
    with b() as s:  # RLS hides it from another tenant even with the hash
        assert api_keys.lookup_by_hash(s, h) is None


def test_touch_last_used_throttled(a, svc):
    with a() as s:
        rec, _ = api_keys.create(s, "touch", ["read"])
    with svc() as s:
        assert api_keys.touch_last_used(s, rec.id) is True
        assert api_keys.touch_last_used(s, rec.id) is False
        s.conn.execute(text("update api_key set last_used_at = now() - interval '2 minutes' where id = :i"),
                       {"i": rec.id})
        assert api_keys.touch_last_used(s, rec.id) is True
        assert api_keys.touch_last_used(s, uuid.uuid4()) is False
