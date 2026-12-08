"""PM optimiser and PFMEA routes on a real Postgres (all migrations, RLS): incidents and CMMS work orders ->
rules.reliability -> recommendations -> accept -> CSV; incidents + approved 8D -> PFMEA rows -> approve -> XLSX.
Needs STORE_TEST_DATABASE_URL; skips otherwise.
"""
from __future__ import annotations

import csv
import io
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
END = datetime(2026, 12, 1, tzinfo=timezone.utc)
T0 = END - timedelta(days=365)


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
        if raw.execute("select to_regclass('public.pm_task')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0029 existed
                files = [REPO / "db" / "migrations" / "0029_pm_pfmea.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("PM Tenant A", "PM Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture
def env(engine, tenants, monkeypatch):
    import store
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    from api.routes import pm as routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(store, "pm_plans", None, raising=False)    # the route falls back to the real module
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, f"PM plant {uuid.uuid4().hex[:5]}").id, "Pack line 4")
        m = machines.create(s, line.id, "Palletizing robot")
        t, inc = T0 + timedelta(days=20), []
        for i, d in enumerate([30, 31, 29, 32, 30, 28, 31]):
            t += timedelta(days=d)
            iid = uuid.uuid4()
            inc.append(iid)
            s.conn.execute(text(
                "insert into incident (id, tenant_id, machine_id, line_id, title, status, severity, fault_code, "
                "started_at, resolved_at, fix_text) values (:id, :t, :m, :l, 'Gripper drops cartons', 'resolved', 2, "
                "'E-101', :st, :st + interval '45 minutes', 'Cups replaced')"),
                {"id": iid, "t": tid, "m": m.id, "l": line.id, "st": t})
        rid = uuid.uuid4()
        s.conn.execute(text(
            "insert into problem_report (id, tenant_id, incident_id, machine_id, line_id, fault_code, kind, status, "
            "title, root_cause, root_cause_category, permanent_fixes, approved_at) values (:id, :t, :i, :m, :l, "
            "'E-101', '8d', 'approved', 'Drops', 'Worn vacuum cups', 'material', '[\"Cup swap on the PM\"]', now())"),
            {"id": rid, "t": tid, "i": inc[0], "m": m.id, "l": line.id})
    c, who = make_client(routes.router)
    who.current = principal(tenant=tid, user=uid, scopes=frozenset({"plant:read", "plant:write", "review:write"}))
    return c, who, {"line": line.id, "machine": m.id, "report": rid}


def test_pm_and_pfmea_flow_on_postgres(env, tenants):
    c, who, ids = env
    line = ids["line"]
    t = c.post(f"/lines/{line}/pm/tasks", json={"machine_id": str(ids["machine"]), "title": "Replace vacuum cups",
                                                "kind": "replacement", "interval_days": 60, "fault_codes": ["E-101"],
                                                "external_id": "PM-100"})
    assert t.status_code == 201, t.text
    out = c.post(f"/lines/{line}/pm/analyse", json={"until": END.isoformat()}).json()
    (rec,) = out["recommendations"]
    assert rec["action"] == "shorten" and rec["stats"]["failures"] == 7 and rec["cmms_task_id"] == "PM-100"
    assert c.post(f"/pm/recommendations/{rec['id']}/decision", json={"accept": True}).json()["status"] == "accepted"
    rows = list(csv.reader(io.StringIO(c.get(f"/lines/{line}/pm/export.csv").content.decode("utf-8-sig"))))
    assert rows[1][0] == rec["id"] and rows[1][5] == "shorten"

    ov = c.get(f"/lines/{line}/pm", params={"until": END.isoformat()}).json()
    assert ov["machines"][0]["fit"]["pattern"] == "wear_out" and ov["counts"]["accepted_not_exported"] == 0

    prop = c.post(f"/lines/{line}/pfmea/propose", json={"until": END.isoformat()}).json()
    (it,) = prop["items"]
    assert it["row"]["cause"] == "Worn vacuum cups" and it["problem_report_id"] == str(ids["report"])
    assert it["row"]["occurrence"] == 7 and len(it["incident_ids"]) == 7
    row = dict(it["row"], effect="Damaged cartons", detection=5,
               detection_controls=[{"kind": "automatic_alarm", "text": "Vacuum low alarm"}])
    assert c.put(f"/pfmea/{it['id']}", json={"row": row}).json()["score"]["action_priority"] == "M"
    assert c.post(f"/pfmea/{it['id']}/status", json={"status": "approved"}).json()["status"] == "approved"
    assert c.post(f"/lines/{line}/pfmea/propose", json={"until": END.isoformat()}).json()["refreshed"] == 1
    assert c.get(f"/lines/{line}/pfmea/export.xlsx").content[:2] == b"PK"

    from v3_harness import principal
    tid_b, uid_b = tenants[1]
    who.current = principal(tenant=tid_b, user=uid_b, scopes=frozenset({"plant:read", "plant:write"}))
    assert c.get(f"/lines/{line}/pm/tasks").status_code == 404
    assert c.get(f"/lines/{line}/pfmea").status_code == 404
    assert c.post(f"/pm/recommendations/{rec['id']}/decision", json={"accept": False, "reason": "x"}).status_code == 404
