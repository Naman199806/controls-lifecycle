"""E2E (brief 216): product tag and good counter come in from a collector, a changeover is detected, a technician's ticks
(sent twice, as a phone retry would) time its steps, a stop with a changeover reason counts, a SMED project is linked,
and a second tenant sees none of it. Real Postgres with row-level security (skips without STORE_TEST_DATABASE_URL; one
fresh database per module). Read-only toward plant systems.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
RW = frozenset({"plant:read", "plant:write"})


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
        if raw.execute("select to_regclass('public.changeover_run')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0216_changeovers.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_detect_tick_steps_and_link_a_project(engine, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import changeovers as routes

    new = lambda: str(uuid.uuid4())  # noqa: E731
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    ids = {k: new() for k in ("ta", "tb", "ua", "ub", "plant", "line", "machine", "conn", "project", "stop")}
    at = lambda mins: now - timedelta(minutes=mins)  # noqa: E731
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for t, u, n in (("ta", "ua", "A"), ("tb", "ub", "B")):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[t], n=f"E2E changeovers {n}")
            x("insert into auth.users (id) values (:u)", u=ids[u])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')", t=ids[t], u=ids[u])
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Plant')", p=ids["plant"], t=ids["ta"])
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Line 1')", l=ids["line"], t=ids["ta"], p=ids["plant"])
        x("insert into machine (id, tenant_id, line_id, name, criticality) values (:m, :t, :l, 'Filler', 3)",
          m=ids["machine"], t=ids["ta"], l=ids["line"])
        x("insert into connection (id, tenant_id, line_id, kind, endpoint_label) values (:c, :t, :l, 'opcua', 'Line 1 OPC UA')",
          c=ids["conn"], t=ids["ta"], l=ids["line"])
        # A runs 30 min at 100/min, stands 20 min, then B at 100/min. Times are minutes before now.
        signal = ("insert into connection_signal (id, tenant_id, connection_id, address, ts, value_num, value_text) "
                  "values (:i, :t, :c, :a, :ts, :n, :x)")
        total = 0
        for ago in range(200, 100, -1):
            total += 100 if ago > 170 or ago <= 150 else 0
            x(signal, i=new(), t=ids["ta"], c=ids["conn"], a="Count", ts=at(ago), n=total, x=None)
        for ago, product in ((200, "A"), (165, "B")):
            x(signal, i=new(), t=ids["ta"], c=ids["conn"], a="Recipe", ts=at(ago), n=None, x=product)
        x("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_text, source) "
          "values (:i, :t, :l, :m, :k, :s, :e, 'Format changeover', 'file')", i=ids["stop"], t=ids["ta"], l=ids["line"],
          m=ids["machine"], k=f"e2e-co-{ids['ta']}", s=at(90), e=at(80))
        x("insert into project (id, tenant_id, line_id, title, kind, owner_name) values (:i, :t, :l, 'SMED A to B', 'improvement', 'Sam')",
          i=ids["project"], t=ids["ta"], l=ids["line"])

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    cl, who = make_client(routes.router)
    cl.raise_server_exceptions = True
    who.current = principal(tenant=ids["ta"], user=ids["ua"], scopes=RW)
    base = f"/lines/{ids['line']}/changeovers"

    assert cl.put(f"{base}/settings", json={"connection_id": ids["conn"], "product_address": "Recipe",
                                            "count_address": "Count", "ideal_rate_per_min": 100}).status_code == 200
    steps = [{"id": "s1", "name": "Drain", "kind": "internal", "target_minutes": 5},
             {"id": "s2", "name": "Change guides", "kind": "internal"}]
    for _ in range(2):                                   # saving a template twice keeps one
        assert cl.put(f"{base}/templates", json={"from_product": "A", "to_product": "B", "planned_minutes": 15,
                                                 "steps": steps}).status_code == 200

    run = new()
    op = lambda kind, ago, **kw: {"client_id": new(), "op": kind, "run_id": run, "line_id": ids["line"],  # noqa: E731
                                  "at": at(ago).isoformat(), **kw}
    items = [op("start", 171, from_product="A", to_product="B"), op("step", 165, step_id="s1"),
             op("step", 160, step_id="s2"), op("details", 155, crew="Crew A", notes="guide bolt"), op("finish", 150)]
    first = cl.post("/changeovers/sync", json={"items": items}).json()["results"]
    again = cl.post("/changeovers/sync", json={"items": items[:3]}).json()["results"]
    assert [r["status"] for r in first] == ["saved"] * 5 and [r["status"] for r in again] == ["duplicate"] * 3

    got = cl.get(base).json()
    log = {e["to_product"] + ":" + str(e["minutes"]): e for e in got["log"]}
    main = log["B:20.0"]                                  # last A part at -171+1, at rate again from -151
    assert (main["from_product"], main["planned_minutes"], main["crew"], main["source"]) == ("A", 15, "Crew A", "data")
    assert [s["minutes"] for s in main["steps"]] == [6, 5]
    assert len(got["templates"]) == 1 and len(got["log"]) == 2          # plus the changeover-reason stop
    assert got["connections"][0]["label"] == "Line 1 OPC UA"
    assert cl.get(f"{base}/floor").json()["open_runs"] == []

    assert cl.post(f"{base}/projects", json={"project_id": ids["project"], "from_product": "A", "to_product": "B"}).status_code == 200
    assert cl.get(base).json()["projects"][0]["title"] == "SMED A to B"

    who.current = principal(tenant=ids["tb"], user=ids["ub"], scopes=RW)
    assert cl.get(base).status_code == 404
    stolen = cl.post("/changeovers/sync", json={"items": [op("step", 1, step_id="s1")]}).json()["results"]
    assert stolen[0]["status"] == "rejected"
