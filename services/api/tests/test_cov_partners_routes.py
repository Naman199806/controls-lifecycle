"""Coverage for api.routes.partners (brief 267): the clean-up paths of connect (a stored secret is dropped when the
connection cannot be saved, the old one when a connection is replaced), an unexpected adapter error that is not a
partner setting, and syncing a connection that is already running. Vault and the adapters are replaced, the
database is real. 403 for API keys, 404 for other tenants' connections, 409 while a sync runs."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import cov_pg
import pytest
from sqlalchemy import text

from api.core.auth import Principal
from api.core.permissions import get_permission_resolver
from api.routes import partners as routes

ADMIN = cov_pg.SCOPES | {"admin"}


@pytest.fixture(scope="module")
def engine():
    yield from cov_pg.engine_gen("cov_partners")


@pytest.fixture(scope="module")
def tenants(engine):
    return cov_pg.seed_tenants(engine)


@pytest.fixture
def api(engine, tenants, monkeypatch):
    c, who = cov_pg.make_real(engine, monkeypatch, routes.router)
    monkeypatch.setattr(routes, "get_engine", lambda: engine)
    cov_pg.act(who, tenants[0], scopes=ADMIN)
    return c, who


@pytest.fixture
def vault(monkeypatch):
    """Vault stand-in: records what was stored and dropped, never touches a real secret store."""
    from store import partner_links as pl

    calls = {"put": [], "drop": []}
    monkeypatch.setattr(pl, "put_secret", lambda svc, tenant, partner, key: calls["put"].append(partner) or f"vault:{len(calls['put'])}")
    monkeypatch.setattr(pl, "drop_secret", lambda svc, ref: calls["drop"].append(ref))
    monkeypatch.setattr(routes, "_vault", lambda fn: fn(None))
    return calls


def test_a_stored_secret_is_dropped_when_the_connection_cannot_be_saved(api, vault, monkeypatch):
    from store import partner_links as pl

    def boom(*a, **k):
        raise RuntimeError("database went away")

    monkeypatch.setattr(pl, "connect", boom)
    c, _ = api
    r = c.post("/partners", json={"partner": "copia", "api_key": "synthetic-token", "org": "acme"})
    assert r.status_code == 500
    assert vault["put"] == ["copia"] and vault["drop"] == ["vault:1"]


def test_reconnecting_drops_the_replaced_secret(api, vault, monkeypatch):
    from store import partner_links as pl

    real = pl.connect
    monkeypatch.setattr(pl, "connect", lambda s, partner, **k: (real(s, partner, **k)[0], "vault:old"))
    c, _ = api
    r = c.post("/partners", json={"partner": "copia", "secret_env": "PARTNER_COPIA_X", "org": "acme"})
    assert r.status_code == 201, r.text
    assert vault["drop"] == ["vault:old"] and vault["put"] == []
    assert "token" not in r.text and "api_key" not in r.text


def test_an_adapter_error_that_is_not_a_partner_setting_is_not_a_422(api, monkeypatch):
    from parser.core.errors import AppError

    import integrations.copia as copia

    class Odd(AppError):
        code = "SOMETHING_ELSE"

    def odd(org):
        raise Odd("not a partner setting")

    monkeypatch.setattr(copia, "check_org", odd)
    c, _ = api
    r = c.post("/partners", json={"partner": "copia", "secret_env": "PARTNER_COPIA_Y", "org": "acme"})
    assert r.status_code != 422 and r.status_code >= 400


def test_sync_while_running_is_409_and_other_tenants_cannot_sync_or_read(api, engine, tenants):
    c, who = api
    made = c.post("/partners", json={"partner": "copia", "secret_env": "PARTNER_COPIA_Z", "org": "acme"})
    assert made.status_code == 201, made.text
    cid = made.json()["id"]
    with engine.begin() as conn:
        conn.execute(text("update partner_connection set status = 'syncing' where id = :i"), {"i": cid})
    running = c.post(f"/partners/{cid}/sync")
    assert running.status_code == 409 and "already running" in running.json()["detail"]
    cov_pg.act(who, tenants[1], scopes=ADMIN)
    assert c.post(f"/partners/{cid}/sync").status_code == 404
    assert c.get(f"/partners/{cid}").status_code == 404
    assert c.delete(f"/partners/{cid}").status_code == 404
    assert c.get("/partners").json()["items"] == []


def test_api_keys_and_missing_admin_scope_are_refused(api, tenants):
    c, who = api
    who.current = Principal(kind="service", user_id=None, tenant_id=tenants[0].tid, scopes=ADMIN)
    r = c.get("/partners")
    assert r.status_code == 403 and "signed-in admin" in r.json()["detail"]
    c.app.dependency_overrides[get_permission_resolver] = lambda: SimpleNamespace(allowed=lambda principal, action: False)
    cov_pg.act(who, tenants[0], scopes=cov_pg.SCOPES)                # not the company's owner or admin
    assert c.get("/partners").status_code == 403
    assert c.post("/partners", json={"partner": "copia", "secret_env": "PARTNER_X", "org": "acme"}).status_code == 403
    assert c.post(f"/partners/{uuid.uuid4()}/sync").status_code == 403
