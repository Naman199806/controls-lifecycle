"""E2E (brief 319): language, glove mode and glare mode follow the person. Saved through the real API on real Postgres
with row-level security; a colleague and a second company see none of it (skips without STORE_TEST_DATABASE_URL).
The two-browser journey is tests/browser/specs/stack/floor-settings.stack.ts.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "services" / "api" / "tests"))


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture()
def world(engine, monkeypatch):
    from contextlib import contextmanager

    from fastapi.testclient import TestClient

    from store import tenant_session
    from test_permissions_routes import auth, make_app

    from api.routes import floor_settings as routes

    ids = {k: str(uuid.uuid4()) for k in ("ta", "tb", "op", "admin", "other")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        x("insert into tenant (id, name) values (:t, 'Sample plant A')", t=ids["ta"])
        x("insert into tenant (id, name, default_locale) values (:t, 'Sample plant B', 'es')", t=ids["tb"])
        for u, t, role in (("op", "ta", "member"), ("admin", "ta", "owner"), ("other", "tb", "owner")):
            x("insert into auth.users (id) values (:u)", u=ids[u])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=ids[t], u=ids[u], r=role)

    @contextmanager
    def db(principal):
        with tenant_session(engine, principal.tenant_id, principal.user_id) as s:
            yield s

    monkeypatch.setattr(routes, "tenant_db", db)
    client = TestClient(make_app(routes.router), raise_server_exceptions=False)
    headers = {u: auth(ids[u], ids["tb" if u == "other" else "ta"]) for u in ("op", "admin", "other")}
    return client, headers


URL = "/me/floor-settings"


def test_settings_follow_the_person_and_stay_theirs(world):
    c, h = world
    assert c.get(URL, headers=h["op"]).json() == {"locale": None, "glove": None, "glare": None, "default_locale": "en"}
    assert c.put(URL, json={"glove": True}, headers=h["op"]).status_code == 200         # before any language is chosen
    assert c.put(URL, json={"locale": "es"}, headers=h["op"]).status_code == 200
    assert c.put(URL, json={"glare": True}, headers=h["op"]).status_code == 200
    assert c.get(URL, headers=h["op"]).json() == {"locale": "es", "glove": True, "glare": True, "default_locale": "en"}
    # a colleague, even an owner, reads their own row; another company sees only its own default
    assert c.get(URL, headers=h["admin"]).json()["locale"] is None
    other = c.get(URL, headers=h["other"]).json()
    assert other == {"locale": None, "glove": None, "glare": None, "default_locale": "es"}
