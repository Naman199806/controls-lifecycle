"""/connections on a real Postgres (all migrations, RLS): store.connections + rules.signals + the KPI read.

A line is connected, its tags mapped, raw values uploaded, the connection turned on: the line KPI report
(the machine Performance page's source) shows OEE and downtime with no file import. Another tenant sees
nothing. Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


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
        if raw.execute("select to_regclass('public.connection')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0045 existed
                files = [REPO / "db" / "migrations" / "0045_connections.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Conn Tenant A", "Conn Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import connections, kpis

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(connections, "_now", lambda: NOW)
    c, who = make_client(connections.router, kpis.router)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1])
    return c, who


def iso(d):
    return d.isoformat().replace("+00:00", "Z")


def t(h, m=0, s=0):
    return datetime(2026, 12, 1, h, m, s, tzinfo=timezone.utc)


def test_connect_map_upload_turn_on_kpis_and_rls(client, engine, tenants):
    from store import lines, machines, plants, tenant_session
    from v3_harness import principal

    c, who = client
    with tenant_session(engine, tenants[0][0], tenants[0][1]) as s:
        line = lines.create(s, plants.create(s, "Conn plant").id, "Bottling line 1")
        filler = machines.create(s, line.id, "Filler 3")
    r = c.post("/connections", json={"line_id": str(line.id), "kind": "opcua", "endpoint_label": "Line 1 KepServer"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    c.post(f"/connections/{cid}/collector/browse", json={"ok": True, "items": [
        {"address": "ns=2;s=Filler3.State", "name": "Filler3/State"},
        {"address": "ns=2;s=Filler3.Good", "name": "Filler3/GoodCount"},
        {"address": "ns=2;s=Filler3.Fault", "name": "Filler3/FaultCode"}]})
    sug = {x["address"]: x for x in c.get(f"/connections/{cid}/browse").json()["suggestions"]}
    assert sug["ns=2;s=Filler3.Good"]["role"] == "good_count" and sug["ns=2;s=Filler3.Good"]["machine_name"] == "Filler 3"
    f = str(filler.id)
    r = c.put(f"/connections/{cid}/map", json={"items": [
        {"address": "ns=2;s=Filler3.State", "machine_id": f, "role": "run_state", "params": {}},
        {"address": "ns=2;s=Filler3.Good", "machine_id": f, "role": "good_count", "params": {"ideal_cycle_seconds": 2}},
        {"address": "ns=2;s=Filler3.Fault", "machine_id": f, "role": "fault_code",
         "params": {"reasons": {"F12": "Jam at infeed"}}}]})
    assert r.status_code == 200, r.text
    vals = [("ns=2;s=Filler3.State", t(6), 1), ("ns=2;s=Filler3.Good", t(6), 0),
            ("ns=2;s=Filler3.Fault", t(6, 29, 59), "F12"), ("ns=2;s=Filler3.State", t(6, 30), 3),
            ("ns=2;s=Filler3.State", t(6, 45), 1), ("ns=2;s=Filler3.Good", t(7), 1350)]
    r = c.post(f"/connections/{cid}/collector/signals",
               json={"items": [{"address": a, "ts": iso(ts), "value": v} for a, ts, v in vals]})
    assert r.status_code == 200 and r.json()["accepted"] == 6, r.text
    p = c.get(f"/connections/{cid}/preview", params={"minutes": 120}).json()
    assert [e["state"] for e in p["events"]] == ["running", "faulted", "running"]
    r = c.post(f"/connections/{cid}/status", json={"on": True})
    assert r.status_code == 200 and r.json()["status"] == "on", r.text
    k = c.get(f"/lines/{line.id}/kpis", params={"days": 1, "end": iso(t(7))}).json()
    (m,) = [x for x in k["by_machine"] if x["key"] == f]
    # 60 min, 15 unplanned (F12) -> availability 45/60; 1350 good x 2 s = 45 min ideal -> performance 100 %
    assert m["availability"] == pytest.approx(0.75) and m["performance"] == pytest.approx(1.0)
    assert m["oee"] == pytest.approx(0.75)
    assert k["pareto_reason"][0]["reason_code"] == "F12" and k["pareto_reason"][0]["minutes"] == 15
    with engine.begin() as conn:
        tr = conn.execute(text("select source, trace from downtime_event where connection_id = :c"), {"c": cid}).one()
    assert tr.source == "connection" and tr.trace[0].startswith("ns=2;s=Filler3.State@")

    who.current = principal(tenant=tenants[1][0], user=tenants[1][1])
    assert c.get(f"/connections/{cid}").status_code == 404
    assert c.get(f"/connections/{cid}/preview").status_code == 404
    assert c.get(f"/lines/{line.id}/kpis").status_code == 404


def test_a_gap_is_kept_once_leaves_the_kpis_and_stays_with_its_tenant(client, engine, tenants):
    """Brief 336: connection_gap under RLS, the upsert by start, and the KPIs worked out again without the stretch."""
    from store import connections, lines, machines, plants, tenant_session
    from v3_harness import principal

    c, who = client
    with tenant_session(engine, tenants[0][0], tenants[0][1]) as s:
        line = lines.create(s, plants.create(s, "Gap plant").id, "Canning line")
        filler = machines.create(s, line.id, "Filler 1")
    cid = c.post("/connections", json={"line_id": str(line.id), "kind": "opcua",
                                       "endpoint_label": "Line 2"}).json()["id"]
    assert c.put(f"/connections/{cid}/map", json={"items": [
        {"address": "ns=2;s=State", "machine_id": str(filler.id), "role": "run_state", "params": {}},
        {"address": "ns=2;s=Good", "machine_id": str(filler.id), "role": "good_count",
         "params": {"ideal_cycle_seconds": 2}}]}).status_code == 200
    vals = [("ns=2;s=State", t(6), 1), ("ns=2;s=Good", t(6), 0), ("ns=2;s=Good", t(7), 900),
            ("ns=2;s=State", t(8), 1)]
    assert c.post(f"/connections/{cid}/collector/signals", json={
        "items": [{"address": a, "ts": iso(ts), "value": v} for a, ts, v in vals]}).status_code == 200
    assert c.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
    for end in (t(7, 30), t(7, 45)):                           # the same start: one row, the later end
        r = c.post(f"/connections/{cid}/collector/gaps", json={"items": [
            {"start": iso(t(7, 15)), "end": iso(end), "reason": "the link dropped", "addresses": ["ns=2;s=Good"]}]})
        assert r.status_code == 200, r.text
    k = c.get(f"/lines/{line.id}/kpis", params={"days": 1, "end": iso(t(8))}).json()
    assert [(g["start"], g["end"]) for g in k["gaps"]] == [(iso(t(7, 15)), iso(t(7, 45)))]
    with engine.begin() as conn:
        spans = conn.execute(text("select started_at, ended_at from production_run where connection_id = :c "
                                  "and ended_at > :a and started_at < :b"),
                             {"c": cid, "a": t(7, 15), "b": t(7, 45)}).fetchall()
    assert spans == []
    with tenant_session(engine, tenants[1][0], tenants[1][1]) as s:
        assert connections.line_gaps(s, line.id, t(6), t(8)) == []
        assert s.conn.execute(text("select count(*) from connection_gap")).scalar_one() == 0


def test_reading_stretches_are_kept_once_leave_a_gap_and_stay_with_their_tenant(client, engine, tenants):
    """Brief 368: connection_reading under RLS, the upsert by the collector's id, the gap between two stretches,
    and the stop that says it was not read after."""
    from store import connections, lines, machines, plants, tenant_session

    from api.routes import stop_reasons

    c, _who = client
    with tenant_session(engine, tenants[0][0], tenants[0][1]) as s:
        line = lines.create(s, plants.create(s, "Read plant").id, "Filling line")
        filler = machines.create(s, line.id, "Filler 2")
    cid = c.post("/connections", json={"line_id": str(line.id), "kind": "opcua",
                                       "endpoint_label": "Line 3"}).json()["id"]
    assert c.put(f"/connections/{cid}/map", json={"items": [
        {"address": "ns=2;s=State", "machine_id": str(filler.id), "role": "run_state", "params": {}}]}).status_code == 200
    assert c.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
    first = {"id": str(uuid.uuid4()), "start": iso(t(6)), "until": iso(t(6, 30)), "ended": None}
    send = {"items": [{"address": "ns=2;s=State", "ts": iso(t(6)), "value": 1},
                      {"address": "ns=2;s=State", "ts": iso(t(6, 10)), "value": 0}], "reading": [first]}
    assert c.post(f"/connections/{cid}/collector/signals", json=send).status_code == 200
    ended = {**first, "until": iso(t(6, 40)), "ended": "power_off"}
    again = {"id": str(uuid.uuid4()), "start": iso(t(7, 30)), "until": iso(t(7, 50)), "ended": None}
    for reading in ([ended, again], [first, again]):                 # a resend, and an older copy, change nothing
        r = c.post(f"/connections/{cid}/collector/health", json={"status": "up", "reading": reading})
        assert r.status_code == 200, r.text
    with tenant_session(engine, tenants[0][0], tenants[0][1]) as s:
        kept = connections.reading_upto(s, uuid.UUID(cid), t(8))
        assert [(x.start, x.until, x.ended) for x in kept] == [(t(7, 30), t(7, 50), None), (t(6), t(6, 40), "power_off")]
        assert [(g.start, g.end) for g in connections.line_gaps(s, line.id, t(6), t(8))] == [(t(6, 40), t(7, 30))]
        stops = stop_reasons.SqlSource().stops(s, uuid.UUID(tenants[0][0]), machine_id=filler.id, line_id=None,
                                               start=t(6))
        assert {(x.stop.started_at, x.stop.ended_at, x.not_read_after) for x in stops} == {
            (t(6, 10), t(6, 40), True), (t(7, 30), t(7, 50), False)}
    with tenant_session(engine, tenants[1][0], tenants[1][1]) as s:
        assert s.conn.execute(text("select count(*) from connection_reading")).scalar_one() == 0
