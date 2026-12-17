"""E2E (brief 243): a plant is walked to pilot ready on real Postgres with row-level security. Stops come in, reasons
are covered, the line gets an owner and a shift calendar, the baseline is locked, and the read-only proof lists the
connection as read. The data-trust line stays red until a monitored signal exists: this scenario has none, and the
checklist says so (it never passes a line it cannot count).

Skips without STORE_TEST_DATABASE_URL (one fresh database per module). Read-only toward plant systems: nothing here
writes to a PLC, MES or CMMS.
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
READ_WRITE = frozenset({"plant:read", "plant:write"})
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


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
        if raw.execute("select to_regclass('public.pilot_baseline_lock')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0243_import_mappings.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_a_line_walks_to_pilot_ready(engine, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import pilot_ready

    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("tenant", "boss", "other_tenant", "other_user", "plant", "line", "machine", "conn", "pos", "person")}
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for t, u, name in ((ids["tenant"], ids["boss"], "E2E pilot ready"), (ids["other_tenant"], ids["other_user"], "Someone else")):
            x("insert into tenant (id, name) values (:t, :n)", t=t, n=name)
            x("insert into auth.users (id) values (:u)", u=u)
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')", t=t, u=u)
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Lakeside Bottling')", p=ids["plant"], t=ids["tenant"])
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Line 2')", l=ids["line"], t=ids["tenant"], p=ids["plant"])
        x("insert into machine (id, tenant_id, line_id, name, criticality) values (:m, :t, :l, 'Filler', 5)",
          m=ids["machine"], t=ids["tenant"], l=ids["line"])

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    cl, who = make_client(pilot_ready.router)
    cl.app.dependency_overrides[pilot_ready.get_now] = lambda: NOW
    who.current = principal(tenant=ids["tenant"], user=ids["boss"], scopes=READ_WRITE)
    check = lambda: cl.get(f"/lines/{ids['line']}/pilot-ready").json()  # noqa: E731
    item = lambda b, k: next(i for i in b["items"] if i["key"] == k)  # noqa: E731

    # 0. An empty line fails all six, each with a fix, and there is nothing to lock yet.
    b = check()
    assert b["passed"] == 0 and b["status"] == "no_data" and b["first_data"] is None and all(i["fix"] for i in b["items"])
    assert cl.post(f"/lines/{ids['line']}/pilot-ready/baseline-lock").status_code == 409
    assert cl.get(f"/lines/{uuid.uuid4()}/pilot-ready").status_code == 404

    # 1. 10 days of stops, half with a reason: not enough days, not enough reasons.
    t, ln = ids["tenant"], ids["line"]
    with engine.begin() as c:
        for d in range(10):
            start = NOW - timedelta(days=20 - d)
            c.execute(text("insert into downtime_event (tenant_id, line_id, natural_key, started_at, ended_at, reason_code, reason_text, planned) "
                           "values (:t, :l, :k, :s, :e, :rc, null, false)"),
                      {"t": t, "l": ln, "k": f"e2e-{d}", "s": start, "e": start + timedelta(minutes=20 + d), "rc": "E102" if d % 2 else None})
    b = check()
    assert item(b, "stop_days")["number"] == "10 days of stops" and not item(b, "stop_days")["passed"]
    assert item(b, "reason_coverage")["number"] == "50% of 10 stops have a reason" and b["status"] == "in_progress"
    assert b["days_since_first_data"] == 20

    # 2. Stops reach 15 days with 9 of 15 reasons... then every stop gets one: coverage 100%.
    with engine.begin() as c:
        for d in range(10, 15):
            start = NOW - timedelta(days=20 - d)
            c.execute(text("insert into downtime_event (tenant_id, line_id, natural_key, started_at, ended_at, reason_code, planned) "
                           "values (:t, :l, :k, :s, :e, 'J17', false)"), {"t": t, "l": ln, "k": f"e2e-{d}", "s": start, "e": start + timedelta(minutes=30)})
        c.execute(text("update downtime_event set reason_code = 'E102' where tenant_id = :t and line_id = :l and reason_code is null"), {"t": t, "l": ln})
    b = check()
    assert item(b, "stop_days")["passed"] and item(b, "reason_coverage")["passed"] and item(b, "reason_coverage")["number"].startswith("100%")

    # 3. A planned stop is not counted as a stop.
    with engine.begin() as c:
        c.execute(text("insert into downtime_event (tenant_id, line_id, natural_key, started_at, ended_at, planned) values (:t, :l, 'e2e-planned', :s, :e, true)"),
                  {"t": t, "l": ln, "s": NOW - timedelta(days=1), "e": NOW - timedelta(days=1) + timedelta(hours=1)})
    assert "of 15 stops" in item(check(), "reason_coverage")["number"]

    # 4. An owner (org chart) and a shift calendar.
    with engine.begin() as c:
        x = lambda sql, **q: c.execute(text(sql), q)  # noqa: E731
        x("insert into org_person (tenant_id, id, name, joined) values (:t, :pe, 'Dana Ruiz', true)", t=t, pe=ids["person"])
        x("insert into org_position (id, tenant_id, person_id, title, level) values (:po, :t, :pe, 'Line lead', 'lead')", po=ids["pos"], t=t, pe=ids["person"])
        x("insert into org_ownership (position_id, tenant_id, kind, target_id) values (:po, :t, 'line', :l)", po=ids["pos"], t=t, l=ln)
        x("insert into line_shift_calendar (line_id, tenant_id, shifts) values (:l, :t, cast(:s as jsonb))", l=ln, t=t, s='[{"name":"A"},{"name":"B"}]')
    b = check()
    assert item(b, "owner")["number"] == "Dana Ruiz" and item(b, "shift_calendar")["number"] == "2 shifts"
    assert [i["key"] for i in b["items"] if not i["passed"]] == ["data_trust", "baseline"]

    # 5. Lock the baseline: it keeps the counts at this moment; a second lock is refused; another tenant never sees it.
    r = cl.post(f"/lines/{ln}/pilot-ready/baseline-lock")
    assert r.status_code == 201 and item(r.json(), "baseline")["passed"] and item(r.json(), "baseline")["number"] == "locked on 2026-12-01"
    assert cl.post(f"/lines/{ln}/pilot-ready/baseline-lock").status_code == 409
    with engine.begin() as c:
        row = c.execute(text("select stops, window_start, window_end from pilot_baseline_lock where line_id = :l"), {"l": ln}).one()
    assert row.stops == 15 and str(row.window_start) == "2026-11-11" and str(row.window_end) == "2026-11-25"
    who.current = principal(tenant=ids["other_tenant"], user=ids["other_user"], scopes=READ_WRITE)
    assert cl.get(f"/lines/{ln}/pilot-ready").status_code == 404                      # RLS: not their line
    assert cl.delete(f"/lines/{ln}/pilot-ready/baseline-lock").status_code == 404
    who.current = principal(tenant=ids["tenant"], user=ids["boss"], scopes=READ_WRITE)

    # 6. Nothing monitored: the data-trust line says so instead of passing.
    b = check()
    assert item(b, "data_trust")["number"] == "no KPIs to check yet" and not b["ready"] and b["passed"] == 5

    # 7. Dashboard: this line, five of six, days since first data.
    d = cl.get("/pilot-ready/dashboard").json()
    mine = next(x for x in d["lines"] if x["line_id"] == ln)
    assert mine["passed"] == 5 and mine["failing"] == ["Data trust score at or above 75%"] and mine["days_since_first_data"] == 20

    # 8. Read-only proof: the connection, direction read, and the signal it reads.
    with engine.begin() as c:
        x = lambda sql, **q: c.execute(text(sql), q)  # noqa: E731
        x("insert into connection (id, tenant_id, line_id, kind, endpoint_label, status) values (:c, :t, :l, 'opcua', 'opc.tcp://10.0.0.5:4840', 'mapped')",
          c=ids["conn"], t=t, l=ln)
        x("insert into signal_map (id, tenant_id, connection_id, address, machine_id, role) values (:i, :t, :c, 'ns=2;s=Filler.Run', :m, 'run_state')",
          i=new(), t=t, c=ids["conn"], m=ids["machine"])
    p = cl.get("/pilot-ready/read-only-proof").json()
    assert [(c["kind"], c["direction"], c["signals_read"]) for c in p["connections"]] == [("opcua", "read", 1)]
    assert p["connections"][0]["reads"] == [{"address": "ns=2;s=Filler.Run", "role": "run_state", "machine": "Filler"}]
    txt = cl.get("/pilot-ready/read-only-proof/text").text
    assert "Direction: read (read only)" in txt and "ns=2;s=Filler.Run  as run state of Filler" in txt
    who.current = principal(tenant=ids["other_tenant"], user=ids["other_user"], scopes=READ_WRITE)
    assert cl.get("/pilot-ready/read-only-proof").json()["connections"] == []          # RLS
