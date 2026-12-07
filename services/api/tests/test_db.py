import pytest
from fastapi import HTTPException

from api import db
from api.core.auth import Principal
from api.core.settings import get_settings


@pytest.fixture
def no_db(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_get_engine_503_without_database_url(no_db):
    with pytest.raises(HTTPException) as e:
        db.get_engine()
    assert e.value.status_code == 503
    assert e.value.detail == "Database not configured"


def test_tenant_db_403_for_ownerless_key(no_db):
    p = Principal(kind="service", user_id=None, tenant_id="t1", scopes=frozenset({"plant:read"}))
    with pytest.raises(HTTPException) as e:
        with db.tenant_db(p):
            pass
    assert e.value.status_code == 403


def test_tenant_db_503_for_owned_principal_without_db(no_db):
    p = Principal(kind="user", user_id="u1", tenant_id="t1")
    with pytest.raises(HTTPException) as e:
        with db.tenant_db(p):
            pass
    assert e.value.status_code == 503


def test_engine_cached_per_url(monkeypatch):
    calls = []
    monkeypatch.setattr("store.make_engine", lambda url: calls.append(url) or object())
    db._engine_for.cache_clear()
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://x/y")
    get_settings.cache_clear()
    try:
        assert db.get_engine() is db.get_engine()
        assert calls == ["postgresql+psycopg://x/y"]
    finally:
        db._engine_for.cache_clear()
        get_settings.cache_clear()
