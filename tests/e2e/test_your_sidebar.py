"""E2E (brief 221): a person pins and renames, resets to the role default, and a plant admin sets the default and locks
a page, over the real API on real Postgres with row-level security (skips without STORE_TEST_DATABASE_URL; one fresh
database per module). A colleague and a second company see none of it.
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
        if raw.execute("select to_regclass('public.sidebar_pref')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0221_sidebar_prefs.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture()
def world(engine, monkeypatch):
    from contextlib import contextmanager

    from store import tenant_session
    from test_permissions_routes import auth, make_app

    from api.routes import sidebar as routes

    ids = {k: str(uuid.uuid4()) for k in ("ta", "tb", "admin", "member", "other", "plant")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for t in ("ta", "tb"):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[t], n=f"Sidebar {t}")
        for u, t, role in (("admin", "ta", "owner"), ("member", "ta", "member"), ("other", "tb", "owner")):
            x("insert into auth.users (id) values (:u)", u=ids[u])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=ids[t], u=ids[u], r=role)
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Plant')", p=ids["plant"], t=ids["ta"])

    @contextmanager
    def db(principal):
        with tenant_session(engine, principal.tenant_id, principal.user_id) as s:
            yield s

    monkeypatch.setattr(routes, "tenant_db", db)
    from fastapi.testclient import TestClient

    client = TestClient(make_app(routes.router), raise_server_exceptions=False)
    headers = {u: auth(ids[u], ids["tb" if u == "other" else "ta"]) for u in ("admin", "member", "other")}
    return client, headers, ids


def test_save_load_reset_and_isolation(world):
    c, h, ids = world
    body = {"pins": [{"key": "home"}, {"key": "tickets", "label": "My queue"}], "groups": []}
    assert c.get("/me/sidebar", headers=h["member"]).json()["prefs"] is None
    assert c.put("/me/sidebar", json=body, headers=h["member"]).status_code == 200
    got = c.get("/me/sidebar", headers=h["member"]).json()
    assert [p["key"] for p in got["prefs"]["pins"]] == ["home", "tickets"]
    assert got["prefs"]["pins"][1]["label"] == "My queue" and got["plant_id"] == ids["plant"]
    assert c.get("/me/sidebar", headers=h["admin"]).json()["prefs"] is None        # a colleague's own row
    other = c.get("/me/sidebar", headers=h["other"]).json()                        # another company
    assert other["prefs"] is None and other["plant_id"] is None
    assert c.delete("/me/sidebar", headers=h["member"]).status_code == 204
    assert c.get("/me/sidebar", headers=h["member"]).json()["prefs"] is None


def test_plant_defaults_and_locks(world):
    c, h, ids = world
    url = f"/plants/{ids['plant']}/sidebar"
    body = {"defaults": {"maintenance": ["home", "tickets"]}, "locked": ["tickets"]}
    assert c.put(url, json=body, headers=h["member"]).status_code == 403
    assert c.put(url, json=body, headers=h["admin"]).status_code == 200
    assert c.get("/me/sidebar", headers=h["member"]).json()["locked"] == ["tickets"]
    four = {"defaults": {}, "locked": ["tickets", "book", "pm", "reports"]}
    assert c.put(url, json=four, headers=h["admin"]).status_code == 422
    assert c.get(url, headers=h["other"]).status_code == 404
    assert c.put(url, json=body, headers=h["other"]).status_code == 404
