"""Process routes on a real Postgres (migrations through 0020, RLS): store.process_params end to end.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from process_fake import drift_csv

REPO = Path(__file__).resolve().parents[3]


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
        if raw.execute("select to_regclass('public.process_parameter')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                    raw.execute(f.read_text(encoding="utf-8"))
            else:
                raw.execute((REPO / "db" / "migrations" / "0020_process_parameters.sql").read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Process A", "Process B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import process as process_routes

    with tenant_session(engine, *tenants[0]) as s:
        m = machines.create(s, lines.create(s, plants.create(s, "Plant").id, "Line").id, "Injection press 2")
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(process_routes.router)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1])
    return c, who, str(m.id)


def test_import_spec_chart_events_and_rls(client, tenants):
    from v3_harness import principal

    c, who, mid = client
    r = c.post(f"/machines/{mid}/process/import", files={"file": ("historian.csv", drift_csv(), "text/csv")})
    assert r.status_code == 200, r.text
    by = {p["name"]: p for p in r.json()["parameters"]}
    assert by["Hold pressure"]["status"] == "drifting" and by["Barrel temp"]["status"] == "in_control"
    pid = by["Hold pressure"]["id"]

    p = c.put(f"/process/parameters/{pid}/spec", json={"lsl": 82, "usl": 87, "target": 85}).json()
    assert p["status"] == "out_of_spec" and p["event_count"] >= 2

    chart = c.get(f"/process/parameters/{pid}/chart", params={"max_points": 50}).json()
    assert chart["total_samples"] == 120 and chart["downsampled"] and chart["limits"]["ucl"] > 85
    events = c.get(f"/machines/{mid}/process/events").json()["items"]
    assert {"spc_rule", "out_of_spec"} <= {e["kind"] for e in events} and all(e["citation"] for e in events)

    # re-importing the same export does not duplicate samples
    c.post(f"/machines/{mid}/process/import", files={"file": ("historian.csv", drift_csv(), "text/csv")})
    assert c.get(f"/process/parameters/{pid}").json()["sample_count"] == 120

    who.current = principal(tenant=tenants[1][0], user=tenants[1][1])
    assert c.get(f"/process/parameters/{pid}/chart").status_code == 404
    assert c.get(f"/machines/{mid}/process/events").json()["items"] == []
    assert c.post(f"/machines/{mid}/process/import",
                  files={"file": ("h.csv", drift_csv(), "text/csv")}).status_code == 404
