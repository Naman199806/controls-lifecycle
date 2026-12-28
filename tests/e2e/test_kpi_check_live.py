"""E2E (brief 369): a live connection's signals and the plant's own export for the same shifts, on a real Postgres
with RLS. Our number from the connection stands beside theirs, the difference is split into its causes, a missing shift
is "not compared", a typed number is named, limits give a verdict, a note changes nothing, the pilot report says it,
and another tenant sees none of it. Synthetic sample data only.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise.
"""
from __future__ import annotations

import io
import os
import uuid
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[2]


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


def _tenant(engine, name):
    with engine.begin() as conn:
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return str(tid), str(uid)


def test_our_live_number_beside_theirs(engine, monkeypatch):
    # two days ago, so both shifts are over whatever time the test runs
    day = datetime.combine(datetime.now(timezone.utc).date() - timedelta(days=2), time(0), timezone.utc)

    def at(hh: int, mm: int = 0) -> str:
        return (day + timedelta(hours=hh, minutes=mm)).isoformat()

    from pypdf import PdfReader
    from v3_harness import make_client, principal

    import store
    from api.routes import connections, kpi_check, kpis, machines, pilot, plants, reports

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(plants.router, machines.router, connections.router, kpis.router, pilot.router,
                         kpi_check.router)
    c.app.dependency_overrides[reports.get_company_namer] = lambda: (lambda p: "Sample Plastics")
    tid, uid = _tenant(engine, "Sample tenant A")
    who.current = principal(tenant=tid, user=uid)

    pid = c.post("/plants", json={"name": "Sample plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 4"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Filler 4"}).json()["id"]
    with store.tenant_session(engine, tid, uid) as s:
        store.shifts.set_calendar(s, uuid.UUID(lid), tz="UTC", planned_output=None, thresholds={},
                                  shifts=[{"name": "A", "start": "06:00", "end": "14:00"},
                                          {"name": "B", "start": "14:00", "end": "22:00"}])

    # -- the live connection: the run state and two counters, as the collector sends them ----------------
    cid = c.post("/connections", json={"line_id": lid, "kind": "opcua", "endpoint_label": "Line 4 PLC"}).json()["id"]
    r = c.put(f"/connections/{cid}/map", json={"items": [
        {"address": "ns=2;s=State", "machine_id": mid, "role": "run_state",
         "params": {"running": ["1"], "stopped": ["0"]}},
        {"address": "ns=2;s=Good", "machine_id": mid, "role": "good_count", "params": {"ideal_cycle_seconds": 30}},
        {"address": "ns=2;s=Reject", "machine_id": mid, "role": "reject_count"}]})
    assert r.status_code == 200, r.text
    assert c.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
    state = [(at(5, 50), 1), (at(7), 0), (at(7, 30), 1), (at(9), 0), (at(9, 2), 1)]
    good = [(at(5, 55), 0), (at(8), 200), (at(13, 59), 800), (at(16), 1000), (at(21, 59), 1500)]
    reject = [(at(5, 55), 0), (at(13), 20)]
    items = [{"address": a, "ts": ts, "value": v} for a, series in
             (("ns=2;s=State", state), ("ns=2;s=Good", good), ("ns=2;s=Reject", reject)) for ts, v in series]
    items.sort(key=lambda x: x["ts"])
    r = c.post(f"/connections/{cid}/collector/signals", json={"items": items})
    assert r.status_code == 200, r.text

    # -- what the plant's own export says about shift A --------------------------------------------------
    counts = ("Line,Shift,Shift start,Shift end,Good,Scrap,Ideal cycle time (s),Availability,OEE\n"
              f"Line 4,A,{at(6)},{at(14)},800,20,30,93.75,83.33\n")
    stops = f"Line,Machine,Start,End,Reason,Planned\nLine 4,Filler 4,{at(7)},{at(7, 30)},Jam,unplanned\n"
    for name, data in (("counts.csv", counts), ("stops.csv", stops)):
        r = c.post("/kpis/import", files={"file": (name, data.encode(), "text/csv")})
        assert r.status_code in (200, 201), r.text

    window = {"from": at(0), "to": at(23)}

    def check():
        r = c.get(f"/lines/{lid}/kpi-check/shifts", params=window)
        assert r.status_code == 200, r.text
        return r.json()

    def shift(body, name):
        return next(x for x in body["shifts"] if x["label"].endswith(name))

    def metric(x, name):
        return next(m for m in x["metrics"] if m["metric"] == name)

    body = check()
    a, b = shift(body, "A"), shift(body, "B")
    assert metric(a, "good")["ours"] == 800 and metric(a, "good")["theirs"] == 800
    assert metric(a, "downtime_minutes")["ours"] == 32 and metric(a, "downtime_minutes")["theirs"] == 30
    assert metric(a, "stops")["difference"] == 1 and metric(a, "oee")["ours"] == pytest.approx(83.333333)
    assert metric(a, "good")["ours_source"] == "live connection · Line 4 PLC"
    assert metric(a, "good")["theirs_source"].startswith("export: counts.csv row 2")
    assert metric(a, "downtime_minutes")["theirs_source"].startswith("export: stop log")
    # no limits yet: the differences and no verdict; B has no number from the plant and is never filled
    assert a["status"] == "no_limits" and body["limits"] is None
    assert b["status"] == "not_compared" and b["not_compared_reason"] == "no_plant_number"
    assert metric(b, "good")["ours"] == 700 and metric(b, "good")["theirs"] is None
    assert [p["minutes"] for p in a["unexplained_stops"]] == [2.0]

    # their stated method explains the two minute stop
    r = c.post(f"/lines/{lid}/kpi-check/method", json={"name": "Sam Ortiz", "values": {"short_stop_minutes": 5}})
    assert r.status_code == 204, r.text
    a = shift(check(), "A")
    down = metric(a, "downtime_minutes")
    assert [(p["cause"], p["amount"]) for p in down["parts"]] == [("short_stops", 2.0)] and down["not_explained"] == 0

    # limits are kept with the pilot
    limits = {"name": "Sam Ortiz", "values": {"good": 5, "downtime_minutes": 5}}
    assert c.post(f"/lines/{lid}/kpi-check/limits", json=limits).status_code == 409
    start = (day - timedelta(days=3)).date().isoformat()
    pilot_id = c.post(f"/lines/{lid}/pilot", json={"start_date": start, "cost_per_hour": 1000,
                                                   "cost_source": "sample figure"}).json()["id"]
    assert c.post(f"/lines/{lid}/kpi-check/limits", json=limits).status_code == 204

    # a named person types shift B
    typed = {"shift_start": at(14), "name": "Priya Shah", "good": 690, "downtime_minutes": 0}
    assert c.post(f"/lines/{lid}/kpi-check/theirs", json=typed).status_code == 204
    body = check()
    a, b = shift(body, "A"), shift(body, "B")
    assert a["status"] == "inside" and b["status"] == "outside"
    assert metric(b, "good")["theirs_source"].startswith("typed by Priya Shah")
    assert metric(b, "good")["not_explained"] == 10
    assert body["summary"]["inside"] == 1 and body["summary"]["outside"] == 1

    # a note changes no number; changed limits keep the old ones
    note = {"shift_start": at(14), "metric": "good", "stance": "wrong", "name": "Priya Shah",
            "reason": "The checkweigher total was read ten minutes early"}
    assert c.post(f"/lines/{lid}/kpi-check/notes", json=note).status_code == 204
    after = shift(check(), "B")
    assert after["metrics"] == b["metrics"] and after["notes"][0]["name"] == "Priya Shah"
    wider = {"name": "Sam Ortiz", "values": {"good": 20}}
    assert c.post(f"/lines/{lid}/kpi-check/limits", json=wider).status_code == 204
    body = check()
    assert body["limits"]["values"]["good"] == 20 and body["earlier_limits"][0]["values"]["good"] == 5
    assert body["limits_agreed_after_start"] is True and shift(body, "B")["status"] == "inside"

    r = c.get(f"/pilots/{pilot_id}/report.pdf")
    assert r.status_code == 200, r.text
    pdf = " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages).split())
    assert "Our live numbers beside the plant's" in pdf
    assert "Inside the limits: 2. Outside: 0." in pdf and "no number from the plant" in pdf
    assert "The limits were changed." in pdf

    # -- another tenant ----------------------------------------------------------------------------------
    other = _tenant(engine, "Sample tenant B")
    who.current = principal(tenant=other[0], user=other[1])
    assert c.get(f"/lines/{lid}/kpi-check/shifts", params=window).status_code == 404
    for path, payload in (("theirs", typed), ("limits", limits), ("notes", note),
                          ("method", {"name": "x", "values": {}})):
        assert c.post(f"/lines/{lid}/kpi-check/{path}", json=payload).status_code == 404, path
    with store.tenant_session(engine, *other) as s:
        for table in ("kpi_check_typed", "kpi_check_terms", "kpi_check_note"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0
