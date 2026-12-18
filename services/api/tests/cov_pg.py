"""Shared helpers for the test_cov_*_routes.py files (brief 267): a throwaway migrated Postgres, two tenants with
an owner and a viewer each, and a client whose principal can be swapped. Skips without STORE_TEST_DATABASE_URL."""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "review:write", "review:read", "ai:use",
                    "inventory:write", "metrics:read", "jobs:read", "rules:read"})
READ = frozenset({"plant:read"})


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def engine_gen(label: str):
    from store import make_engine

    sys.path.insert(0, str(REPO / "tests" / "stack"))
    from fresh_db import fresh_database

    with fresh_database(_url(), label) as url:
        eng = make_engine(url)
        with eng.begin() as conn:
            raw = conn.connection.driver_connection
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
        yield eng
        eng.dispose()


class T:
    """One tenant: id, owner user, viewer user."""

    def __init__(self, tid, owner, viewer):
        self.tid, self.owner, self.viewer = str(tid), str(owner), str(viewer)


def seed_tenants(engine) -> tuple[T, T]:
    out = []
    with engine.begin() as conn:
        for name in ("Cov tenant A", "Cov tenant B"):
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            users = []
            for role in ("owner", "viewer"):
                uid = uuid.uuid4()
                conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
                conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                             {"t": tid, "u": uid, "r": role})
                users.append(uid)
            out.append(T(tid, *users))
    return out[0], out[1]


def make(engine, monkeypatch, *routers):
    from v3_harness import make_client

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    return make_client(*routers)


def act(who, t: T, role: str = "owner", scopes=SCOPES):
    from v3_harness import principal

    who.current = principal(tenant=t.tid, user=t.owner if role == "owner" else t.viewer, scopes=scopes)


def plant_line(engine, t: T, plant="Plant", line="Line 1"):
    """A plant and a line in tenant t; returns (plant_id, line_id) as strings."""
    from store import lines, plants, tenant_session

    with tenant_session(engine, t.tid, t.owner) as s:
        p = plants.create(s, plant)
        ln = lines.create(s, p.id, line)
    return str(p.id), str(ln.id)


def make_real(engine, monkeypatch, *routers):
    """Like make(), but scope checks and the permission matrix run for real: who.current is the authenticated
    principal, so a missing scope is 403 and a viewer is refused by `require_permission`."""
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from api.core.auth import get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from v3_harness import AsUser

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    who = AsUser()

    class Authn:
        def require(self, scope=None):
            async def dependency(request):
                p = who.current
                if scope is not None and not p.has_scope(scope):
                    raise HTTPException(403, "Not allowed to perform this action")
                request.state.principal = p
                yield p
            return dependency

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.dependency_overrides[get_authenticator] = lambda: Authn()
    for r in routers:
        app.include_router(r)
    return TestClient(app, raise_server_exceptions=False), who
