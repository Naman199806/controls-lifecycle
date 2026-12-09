"""E2E (brief 127): the try-it sandbox over the real store, no login, and the files-only trial.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise):
1. Create a sandbox (no auth); the token is returned once and the 24 h counter is shown.
2. Walk the guided path through the API: fault -> fix (PLC rung, manual page, WO, spare) -> discontinued drive with
   no spare -> cockpit. Every claim is cited to a sandbox file; no compatibility verdict is ever given.
3. The ask box returns canned answers and runs out of budget; no LLM is involved.
4. Expiry: an expired sandbox answers 410 and the purge deletes its tenant.
5. Rate limit: the create route answers 429 with Retry-After.
6. Files-only trial: a signed-in user marks their workspace; the flags are pinned off.
Synthetic data only; no LLM, no network.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

from test_equipment_risk import GRANTS, SUPABASE_SHIM, _psycopg  # noqa: E402


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine
    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        raw.execute(SUPABASE_SHIM)
        if conn.exec_driver_sql("select to_regclass('public.tenant')").scalar() is None:
            for f in sorted(MIGRATIONS.glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
        raw.execute(GRANTS)
    yield eng, _psycopg(url)
    eng.dispose()
    if container is not None:
        container.stop()


@pytest.fixture
def app(engine, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core import install
    from api.core.settings import Settings, get_settings
    from api.routes import sandbox as route

    eng, url = engine
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    api = FastAPI()
    install(api, Settings(APP_ENV="test", RATE_LIMIT_PER_MIN=0))
    api.include_router(route.router)
    limiter = route.SandboxLimiter(create_per_min=3, read_per_min=0)
    api.dependency_overrides[route.get_limiter] = lambda: limiter
    yield type("A", (), {"client": TestClient(api, raise_server_exceptions=False), "engine": eng, "route": route,
                         "api": api})
    get_settings.cache_clear()


def _h(token):
    return {"X-Sandbox-Token": token}


def test_guided_path_expiry_and_rate_limit(app):
    from sqlalchemy import text

    c = app.client
    made = c.post("/public/sandbox")
    assert made.status_code == 201, made.text
    j = made.json()
    token = j["token"]
    assert token.startswith("sbx_") and j["synthetic"] is True and j["plant"] == "Riverside Packaging"
    assert 86_000 < j["seconds_left"] <= 86_400 and j["steps"] == ["fault", "fix", "no-spare", "cockpit"]
    assert "set-cookie" not in made.headers

    # no token, or a made-up one: refused, never an empty page
    assert c.get("/public/sandbox/session").status_code == 401
    assert c.get("/public/sandbox/session", headers=_h("sbx_made-up")).status_code == 410
    assert "token" not in c.get("/public/sandbox/session", headers=_h(token)).json() or \
        c.get("/public/sandbox/session", headers=_h(token)).json()["token"] is None

    # the guided path, every claim cited to a file we wrote
    fault = c.get("/public/sandbox/path/fault", headers=_h(token)).json()
    assert "F004" in fault["headline"] and {x["locator"] for x in fault["citations"]} >= {"WO-20931", "WO-21102"}
    fix = c.get("/public/sandbox/path/fix", headers=_h(token)).json()
    cites = {x["label"]: x for x in fix["citations"]}
    assert cites["PLC rung"]["locator"] == "rung 15" and "DRV3_FLT" in cites["PLC rung"]["quote"]
    assert cites["Manual"]["locator"] == "page 112" and "DC bus" in cites["Manual"]["quote"]
    assert fix["spare"]["on_hand"] == 0  # 22B-D012N104 and its typo'd lowercase twin both read as zero
    assert len(fix["spare"]["rows"]) == 2
    nospare = c.get("/public/sandbox/path/no-spare", headers=_h(token)).json()
    assert nospare["spare"]["lifecycle"] == "discontinued" and nospare["spare"]["on_hand"] == 0
    text_all = (nospare["headline"] + nospare["body"]).lower()
    assert "a person" in text_all and "compatible" not in text_all.replace("not a compatibility", "")
    assert any(x["locator"] == "page 131" for x in nospare["citations"])
    cockpit = c.get("/public/sandbox/cockpit", headers=_h(token)).json()
    assert cockpit["counts"]["work_orders_for_drive_3"] >= 3 and cockpit["counts"]["rows_cleaned_up"] >= 4
    assert any("22B-D012N104" in n for n in cockpit["cleanup_notes"])
    assert c.get("/public/sandbox/path/bogus", headers=_h(token)).status_code == 404
    assert len(c.get("/public/sandbox/path", headers=_h(token)).json()) == 4
    sess = c.get("/public/sandbox/session", headers=_h(token)).json()
    assert sess["visited"] == ["fault", "fix", "no-spare", "cockpit"] or sorted(sess["visited"]) == sorted(sess["steps"])

    # canned answers with a per-session budget; no model anywhere
    a = c.post("/public/sandbox/ask", json={"question": "Why did Drive 3 fault?"}, headers=_h(token))
    assert a.status_code == 200 and a.json()["canned"] is True and "F004" in a.json()["answer"]
    left = a.json()["asks_left"]
    for _ in range(left):
        r = c.post("/public/sandbox/ask", json={"question": "spare?"}, headers=_h(token))
    assert r.json()["asks_left"] == 0
    assert c.post("/public/sandbox/ask", json={"question": "more"}, headers=_h(token)).status_code == 429

    # expiry: the same token stops working, the purge removes the tenant
    from store import sandbox as sb, service_session
    with service_session(app.engine) as s:
        row = sb.get(s, token)
        s.conn.execute(text("update sandbox_session set created_at = now() - interval '25 hours', "
                            "expires_at = now() - interval '1 hour' where id = :i"), {"i": row.id})
        tid = row.tenant_id
    assert c.get("/public/sandbox/session", headers=_h(token)).status_code == 410
    assert c.get("/public/sandbox/cockpit", headers=_h(token)).status_code == 410
    with service_session(app.engine) as s:
        assert sb.purge_expired(s) >= 1
        n = lambda q, p: s.conn.execute(text(q), p).scalar_one()
        assert n("select count(*) from tenant where id = :t", {"t": tid}) == 0

    # abuse limit on creating sandboxes: the bucket of 3 (one used above) runs dry
    codes = [c.post("/public/sandbox").status_code for _ in range(3)]
    assert codes[-1] == 429 and c.post("/public/sandbox").headers["retry-after"]


def test_files_only_trial_security_paragraph_and_pinned_flags(app, engine):
    from sqlalchemy import text
    from v3_harness import make_client, principal

    c = app.client
    st = c.get("/public/sandbox/files-only").json()
    assert "no network path" in st["statement"] and "installs no collector" in st["statement"]
    assert st["collector_enabled"] is False and st["network_access"] is False

    eng, _ = engine
    uid = uuid.uuid4()
    with eng.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Trial e2e') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    tc, who = make_client(app.route.router)
    who.current = principal(str(tid), str(uid))
    assert tc.get("/trial/files-only").status_code == 404
    started = tc.post("/trial/files-only")
    assert started.status_code == 201, started.text
    assert tc.post("/trial/files-only").json()["started_at"] == started.json()["started_at"]
    got = tc.get("/trial/files-only").json()
    assert (got["collector_enabled"], got["network_access"], got["files_only"]) == (False, False, True)
