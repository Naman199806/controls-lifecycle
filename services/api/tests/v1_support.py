"""Shared setup for the /v1 tests: an app with only the v1 router, a switchable principal, a real Postgres."""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
from api.core.errors import ErrorMiddleware, install_error_handlers

REPO = Path(__file__).resolve().parents[3]
READ, WRITE = "plant:read", "plant:write"


def db_url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def migrated_engine():
    from store import make_engine

    eng = make_engine(db_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    return eng


def make_tenant(engine, name: str) -> tuple[str, str]:
    with engine.begin() as conn:
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": tid, "u": uid})
    return str(tid), str(uid)


class SwitchAuth(Authenticator):
    def __init__(self):
        super().__init__(AuthConfig(), None)
        self.principal = None

    def authenticate(self, request):
        return self.principal


def make_app(*routers):
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    auth = SwitchAuth()
    app.dependency_overrides[get_authenticator] = lambda: auth
    for r in routers:
        app.include_router(r)
    return SimpleNamespace(client=TestClient(app, raise_server_exceptions=False), auth=auth, app=app)


def as_user(env, tenant, user, scopes=(READ, WRITE, "admin")):
    env.auth.principal = Principal("user", user, tenant, frozenset(scopes))


def as_key(env, tenant, user, scopes=(READ,)):
    """An API key: a service principal that acts as the user who created it."""
    env.auth.principal = Principal("service", user, tenant, frozenset(scopes))


def seed_plant(engine, tenant_id: str, plant="Plant 1", line="Line 1", machine="Press 1"):
    with engine.begin() as conn:
        pid = conn.execute(text("insert into plant (tenant_id, name) values (:t, :n) returning id"), {"t": tenant_id, "n": plant}).scalar_one()
        lid = conn.execute(text("insert into line (tenant_id, plant_id, name) values (:t, :p, :n) returning id"), {"t": tenant_id, "p": pid, "n": line}).scalar_one()
        mid = conn.execute(text("insert into machine (tenant_id, line_id, name) values (:t, :l, :n) returning id"), {"t": tenant_id, "l": lid, "n": machine}).scalar_one()
    return str(pid), str(lid), str(mid)
