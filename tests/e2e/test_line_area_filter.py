"""E2E (brief 346): areas everywhere. From zero: a line of 14 machines, three approved areas and one machine in none,
a week of stops, work orders and counts. Then every filtered read, the per-area numbers adding up to the line, "my area",
an alert limited to an area, and a second company that sees none of it.

Run: STORE_TEST_DATABASE_URL=... pytest <this file>. Synthetic data only.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")


def _url() -> str:
    url = os.environ["STORE_TEST_DATABASE_URL"]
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
        raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
        for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def _company(engine, name):
    from sqlalchemy import text

    tid, uid = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant (id, name) values (:t, :n)"), {"t": tid, "n": name})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return tid, uid


def _client(engine, monkeypatch, tid, uid):
    from fastapi.testclient import TestClient

    for k, v in {"APP_ENV": "dev", "DATABASE_URL": _url(), "DEV_TENANT_ID": str(tid), "DEV_USER_ID": str(uid)}.items():
        monkeypatch.setenv(k, v)
    for k in ("REDIS_URL", "INGEST_API_KEY", "JOBS_MODE", "SUPABASE_JWT_SECRET", "SUPABASE_JWKS_URL",
              "API_KEYS_JSON"):
        monkeypatch.delenv(k, raising=False)
    from api.core.settings import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr("api.db._engine_for", lambda url: engine)
    from api.main import create_app

    return TestClient(create_app())


def _line(client, name, count):
    plant = client.post("/plants", json={"name": f"Sample plant for {name}"}).json()["id"]
    line = client.post(f"/plants/{plant}/lines", json={"name": name}).json()["id"]
    machines = [client.post(f"/lines/{line}/machines", json={"name": f"Sample machine {n:02d}"}).json()["id"]
                for n in range(1, count + 1)]
    return plant, line, machines


def _areas(machines):
    return [{"id": "a1", "name": "Filling", "machine_ids": machines[0:5]},
            {"id": "a2", "name": "Capping", "machine_ids": machines[5:9]},
            {"id": "a3", "name": "Packing", "machine_ids": machines[9:13]}]          # machines[13] is in no area


def _rows(engine, tid, line, machines):
    """A stop, a work order and a count on one machine of each area and on the machine in none, plus a line-wide count."""
    from sqlalchemy import text

    now = datetime.now(timezone.utc).replace(microsecond=0)
    with engine.begin() as conn:
        for k, (m, minutes) in enumerate(((machines[0], 40), (machines[6], 20), (machines[10], 50), (machines[13], 35))):
            start = now - timedelta(hours=3 + k)
            stop = {"i": uuid.uuid4(), "t": tid, "l": line, "m": m, "k": f"s{k}", "a": start,
                    "b": start + timedelta(minutes=minutes)}
            conn.execute(text("insert into downtime_event (id, tenant_id, line_id, machine_id, natural_key, started_at, "
                              "ended_at, reason_text, oee_loss) values (:i, :t, :l, :m, :k, :a, :b, 'Sample jam', true)"),
                         stop)
            conn.execute(text("insert into work_order (tenant_id, machine_id, description, opened_at, closed_at, "
                              "downtime_minutes, wo_type, failure_code) values (:t, :m, 'Sample jam', :a, :b, :n, "
                              "'corrective', 'JAM')"), {**stop, "n": minutes})
        for k, (m, scrap) in enumerate(((machines[0], 3), (machines[6], 2), (machines[10], 5), (None, 11))):
            conn.execute(text("insert into production_run (tenant_id, line_id, machine_id, natural_key, shift, started_at, "
                              "ended_at, good_count, scrap_count, ideal_cycle_seconds) values (:t, :l, :m, :k, 'A', :a, "
                              ":b, 1000, :s, 2)"),
                         {"t": tid, "l": line, "m": m, "k": f"r{k}", "s": scrap, "a": now - timedelta(hours=8),
                          "b": now - timedelta(minutes=5)})


def test_areas_everywhere(engine, monkeypatch):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    tid, uid = _company(engine, "Sample Juice Co.")
    with _client(engine, monkeypatch, tid, uid) as client:
        plant, line, machines = _line(client, "Bottling line", 14)
        _, short, few = _line(client, "Short line", 12)
        _rows(engine, tid, line, machines)

        # nothing is offered until a person approves areas, and never on a line of 12 machines or fewer
        assert client.get(f"/lines/{line}/area-filter").json()["offered"] is False
        assert client.put(f"/lines/{line}/areas", json={"areas": _areas(machines)}).status_code == 200
        assert client.put(f"/lines/{short}/areas", json={"areas": [
            {"id": "a1", "name": "All", "machine_ids": few}]}).status_code == 200
        assert client.get(f"/lines/{short}/area-filter").json()["offered"] is False
        whole_short = client.get(f"/focus/home?line_id={short}").json()
        in_area = client.get(f"/focus/home?line_id={short}&area=a1").json()
        for home in (whole_short, in_area):             # a rolling week: its edges move between the two reads
            del home["downtime"]["start"], home["downtime"]["end"]
        assert in_area == whole_short

        offered = client.get(f"/lines/{line}/area-filter").json()
        assert offered["offered"] and offered["total"] == 14 and offered["since"]
        assert [a["name"] for a in offered["areas"]] == ["Filling", "Capping", "Packing"]
        assert offered["not_in_area"] == [machines[13]] and offered["my_area"] is None

        # numbers per area add up to the line
        numbers = client.get(f"/lines/{line}/area-numbers?days=7").json()
        assert [a["area_id"] for a in numbers["areas"]] == ["a1", "a2", "a3", "none"]
        for field in ("machines", "stops", "downtime_seconds", "scrap"):
            assert sum(a[field] for a in numbers["areas"]) == numbers["line"][field], field
        assert (numbers["line"]["stops"], numbers["line"]["downtime_seconds"], numbers["line"]["scrap"]) == (4, 145 * 60, 21)
        assert numbers["areas"][-1]["scrap"] == 11 and numbers["areas"][2]["mttr_minutes"] == 50.0

        # overview: the area's numbers only, open stops elsewhere counted, whole line unchanged
        packing = client.get(f"/focus/home?line_id={line}&area=a3").json()
        whole = client.get(f"/focus/home?line_id={line}").json()
        assert (packing["area_name"], packing["week"]["stops"], whole["week"]["stops"]) == ("Packing", 1, 4)
        assert whole["area_name"] is None
        assert client.get(f"/focus/home?line_id={line}&area=gone").json() == whole

        # stops with no reason, and coverage
        queue = client.get(f"/lines/{line}/stop-reasons/queue?area=none").json()
        assert [s["machine_id"] for s in queue["stops"]] == [machines[13]] and queue["waiting_elsewhere"] == 3
        cover = client.get(f"/lines/{line}/stop-reasons/coverage?area=a1").json()
        assert cover["downtime_minutes"] == 40

        # shift report: one area's facts and numbers
        report = client.post(f"/lines/{line}/shift-reports", json={"shift": "current"})
        assert report.status_code < 300, report.text
        view = client.get(f"/shift-reports/{report.json()['id']}/area?area=a3")
        assert view.status_code == 200, view.text
        assert view.json()["area_name"] == "Packing" and view.json()["total"] == 14
        keys = [s["key"] for s in view.json()["sections"] if s["facts"]]
        assert "output" not in keys

        # handover lines know their machine
        handover = client.post(f"/lines/{line}/handovers", json={
            "shift_name": "A", "start_at": (now - timedelta(hours=8)).isoformat(), "end_at": now.isoformat()})
        assert handover.status_code == 200, handover.text
        assert {i["machine_id"] for i in handover.json()["items"] if i["machine_id"]} <= set(machines)
        assert any(i["machine_id"] for i in handover.json()["items"])

        # rounds and the department's stops take the same choice
        assert client.get(f"/plants/{plant}/rounds?line_id={line}&area=a1").status_code == 200
        assert client.get(f"/plants/{plant}/rounds/compliance?line_id={line}&area=a1").status_code == 200
        parts = client.get(f"/plants/{plant}/stop-causes").json()
        assert {p["machine_id"] for p in parts} == {machines[0], machines[6], machines[10], machines[13]}
        assert {p["line_id"] for p in parts} == {line}

        # my area: only my own default
        persona = client.get("/me/profile").json()["persona_source"]
        pick = lambda area: client.put("/me/profile", json={"my_area": {"line_id": line, "area_id": area}})
        assert pick("nope").status_code == 422
        saved = pick("a3")
        assert saved.status_code == 200, saved.text
        assert saved.json()["persona_source"] == persona                        # nothing else changed
        assert [(x["line_name"], x["my_area"]) for x in client.get("/me/areas").json()["lines"]] == [("Bottling line", "a3")]
        assert client.get(f"/lines/{line}/area-filter").json()["my_area"] == "a3"
        assert client.get(f"/focus/home?line_id={line}").json() == whole        # no read is filtered by it

        _alerts(engine, client, tid, uid, line, machines)

        # areas change: past numbers follow the areas as they are now
        moved = _areas(machines)
        moved[2]["machine_ids"] = machines[9:14]
        assert client.put(f"/lines/{line}/areas", json={"areas": moved}).status_code == 200
        after = client.get(f"/lines/{line}/area-numbers?days=7").json()
        assert after["areas"][2]["stops"] == 2 and after["areas"][-1]["stops"] == 0
        assert after["line"]["downtime_seconds"] == numbers["line"]["downtime_seconds"]

    other_tid, other_uid = _company(engine, "Sample Other Co.")
    with _client(engine, monkeypatch, other_tid, other_uid) as other:
        for path in (f"/lines/{line}/area-filter", f"/lines/{line}/area-numbers", f"/lines/{line}/stop-reasons/queue?area=a1",
                     f"/focus/home?line_id={line}&area=a1", f"/shift-reports/{report.json()['id']}/area?area=a1"):
            assert other.get(path).status_code == 404, path
        assert other.put("/me/profile", json={"my_area": {"line_id": line, "area_id": "a1"}}).status_code == 404
        assert other.get("/me/areas").json() == {"lines": []}


def _alerts(engine, client, tid, uid, line, machines):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    """An area-limited "line down" rule hears its own area (and nothing else); without a limit nothing is lost."""
    from sqlalchemy import text

    from worker.jobs_alert_rules import evaluate_tenant

    with engine.begin() as conn:
        conn.execute(text("insert into line_steward (id, tenant_id, line_id, user_id, role, display_name) "
                          "values (:i, :t, :l, :u, 'owner', 'Sample owner')"), {"i": uuid.uuid4(), "t": tid, "l": line, "u": uid})
    rule = {"kind": "line_down", "threshold": 10, "channel": "in_app", "area_id": "a3"}
    saved = client.put(f"/lines/{line}/alert-rules", json={"rules": [rule]})
    assert saved.status_code == 200, saved.text
    assert {r["kind"]: r["area_id"] for r in saved.json()["rules"]}["line_down"] == "a3"
    evaluate_tenant(engine, tid, now=now)
    heard = [a for a in client.get("/me/alerts").json()["items"] if a["kind"] == "line_down"]
    assert len(heard) == 1 and "50 min" in heard[0]["title"]
