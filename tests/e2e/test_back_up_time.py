"""E2E (brief 152): the moment a stop starts, the line owner sees when the line usually runs again.

1. Line 2's filler stops with F004. The tech opens an incident from the stop log's open stop. The line has no
   history yet, so the card says "Not enough history yet." and shows no number.
2. Over the past weeks the filler had four F004 stops in the stop log; each was opened as an incident and resolved
   with what fixed it. The capper's jams exist only as CMMS work orders.
3. The new stop's card now reads "Usually running again in about ... (4 past stops, ...)": machine + fault from
   the stop log, every past stop listed with its date, minutes, the fix the tech wrote, and a link to its incident.
4. The capper's jam has no stop-log history, so its estimate is labelled as coming from stops found in work orders.
5. Another company never sees the line.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). No network, no LLM (no ai:use scope,
so resolving writes no AI summary). Routers mounted on a local app (api.main is lead-owned; see PR notes).
Read-only toward plant systems.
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
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SCOPES = frozenset({"plant:read", "plant:write"})


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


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
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted(MIGRATIONS.glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def make_company(engine, name: str) -> tuple[str, str]:
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"{name} {uuid.uuid4().hex[:6]}"}).scalar_one()
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


def stop_log_event(s, tid, line, machine, start: datetime, minutes: float | None, code: str):
    """A stop from the plant's stop log (as the HMI alarm import or a live connection writes it)."""
    eid = uuid.uuid4()
    is_open = minutes is None
    s.conn.execute(text(
        "insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
        "reason_code, source, is_open, live_state) values (:id, :t, :l, :m, :k, :a, :b, :c, :src, :o, :ls)"),
        {"id": eid, "t": tid, "l": line, "m": machine, "k": str(eid), "a": start,
         "b": start + timedelta(minutes=minutes or 0), "c": code, "src": "opcua" if is_open else "file",
         "o": is_open, "ls": "faulted" if is_open else None})
    return eid


# The filler's past F004 stops (days ago, minutes, what fixed it) and the capper's jams in the CMMS only.
FILLER_PAST = [(3, 35, "Reset the VFD, cleared F004"), (10, 50, "Replaced the drive fan"),
               (21, 40, "Reset the VFD, cleared F004"), (40, 45, "Tightened the encoder cable")]
CAPPER_WOS = [(5, 20, "Cleared bottle jam at the infeed"), (15, 30, "Jam at the chuck turret, cleared"),
              (30, 25, "Jam: adjusted the cap chute")]


def test_expected_back_up_time_end_to_end(engine, monkeypatch):
    import api.db
    from api.routes import back_up_time, incidents as incident_routes
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    monkeypatch.setattr(api.db, "get_engine", lambda: engine)
    c, who = make_client(incident_routes.router, back_up_time.router)
    c.app.dependency_overrides[incident_routes.get_incident_llm] = lambda: None
    tid, uid = make_company(engine, "Back-up plant")
    who.current = principal(tenant=tid, user=uid, scopes=SCOPES)
    now = datetime.now(timezone.utc).replace(microsecond=0)

    with tenant_session(engine, tid, uid) as s:
        p = plants.create(s, "Akron bottling")
        line = lines.create(s, p.id, "Bottling line 2")
        filler = machines.create(s, line.id, "Filler")
        capper = machines.create(s, line.id, "Capper")
        open_stop = stop_log_event(s, tid, line.id, filler.id, now - timedelta(minutes=4), None, "F004")

    # 1. the stop starts; no history yet: no number
    r = c.post("/incidents", json={"title": "Filler stopped: F004", "machine_id": str(filler.id), "fault_code": "F004",
                                   "downtime_event_id": str(open_stop)})
    assert r.status_code == 201, r.text
    current = r.json()["id"]
    e = c.get(f"/back-up-time/incidents/{current}").json()
    assert e["basis"] == "none" and e["median_minutes"] is None and e["sentence"] == "Not enough history yet."

    # 2. the line's past: four F004 stops in the stop log, each worked as an incident and resolved with its fix
    past_ids = []
    with tenant_session(engine, tid, uid) as s:
        events = [stop_log_event(s, tid, line.id, filler.id, now - timedelta(days=d), m, "F004")
                  for d, m, _ in FILLER_PAST]
        for d, m, desc in CAPPER_WOS:
            opened = now - timedelta(days=d)
            s.conn.execute(text(
                "insert into work_order (id, tenant_id, machine_id, external_id, opened_at, closed_at, failure_code, "
                "description, downtime_minutes, wo_type, match_status) values (:id, :t, :m, :x, :o, :c, 'J12', :d, "
                ":dm, 'corrective', 'matched')"),
                {"id": uuid.uuid4(), "t": tid, "m": capper.id, "x": f"WO-{d}", "o": opened,
                 "c": opened + timedelta(hours=2), "d": desc, "dm": m})
    for eid, (_, _, fix) in zip(events, FILLER_PAST):
        r = c.post("/incidents", json={"title": "Filler stopped: F004", "machine_id": str(filler.id),
                                       "fault_code": "F004", "downtime_event_id": str(eid)})
        assert r.status_code == 201, r.text
        past_ids.append(r.json()["id"])
        r = c.post(f"/incidents/{past_ids[-1]}/status", json={"status": "resolved", "fix_text": fix})
        assert r.status_code == 200, r.text

    # 3. the open stop's card: a number, its range and count, and every past stop with its fix and its incident
    e = c.get(f"/back-up-time/incidents/{current}").json()
    assert (e["basis"], e["source"], e["count"]) == ("machine_fault", "stop_log", 4)
    # version 2 (brief 167): recency-weighted median, and "8 in 10 within X" (4 stops: too few to calibrate, noted)
    assert e["method_version"] == "back-up-time-2" and e["coverage_target"] == 0.8 and e["calibrated_on"] == 0
    assert e["median_minutes"] == 40.0 and e["upper_minutes"] == 47.0
    assert e["sentence"] == "Usually running again in about 40 min (4 past stops; 8 in 10 within 47 min)."
    assert e["trust_label"] == "Rule estimate" and "rules.back_up_time" in e["source_cited"]
    assert [s["minutes"] for s in e["stops"]] == [35.0, 50.0, 40.0, 45.0]                  # newest first
    assert [s["fixed_by"] for s in e["stops"]] == [f for _, _, f in FILLER_PAST]
    assert [s["link"] for s in e["stops"]] == [f"/incidents/{i}" for i in past_ids]
    assert not any(s["outlier"] for s in e["stops"])

    # the same estimate by line + machine + fault (troubleshoot header, phone digest)
    e2 = c.get("/back-up-time", params={"line_id": str(line.id), "machine_id": str(filler.id),
                                        "fault_code": "f004"}).json()
    assert e2["sentence"] == e["sentence"]

    # 4. the capper's jams: no stop log, so the stops found in work orders, labelled
    e3 = c.get("/back-up-time", params={"line_id": str(line.id), "machine_id": str(capper.id),
                                        "fault_code": "J12"}).json()
    assert (e3["source"], e3["count"], e3["median_minutes"]) == ("work_orders", 3, 25.0)
    assert e3["source_label"] == "From stops found in work orders"
    assert any("less exact" in n for n in e3["notes"])

    # 5. another company never sees the line or the incident
    other, ouid = make_company(engine, "Other plant")
    who.current = principal(tenant=other, user=ouid, scopes=SCOPES)
    assert c.get("/back-up-time", params={"line_id": str(line.id)}).status_code == 404
    assert c.get(f"/back-up-time/incidents/{current}").status_code == 404
