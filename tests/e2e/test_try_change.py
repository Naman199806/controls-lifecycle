"""E2E (brief 347): MES files -> "what if this stopped less?" at one machine -> too little data gives no number ->
keep a try as an improvement project -> the change is made, the project is done, the result check runs -> the
estimate stands beside what was measured. Real stores on Postgres with row-level security, a second company sees
none of it. Synthetic data only; no LLM.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

SCOPES = frozenset({"plant:read", "plant:write", "ingest:write"})
BEFORE_END = "2026-11-15T00:00:00Z"


def counts(first: date, days: int, good: int) -> bytes:
    rows = ["Date,Shift,Line,Shift Start,Shift End,Good,Scrap,Ideal Cycle Time (s)"]
    for i in range(days):
        rows.append(f"{first + timedelta(i)},A,Filler line 1,06:00,14:00,{good + (i % 3) * 60},120,3")
    return ("\n".join(rows) + "\n").encode()


def stops(first: date, days: int, jams_a_day: int) -> bytes:
    rows = ["Start Time,End Time,Machine,Line,Reason Code,Reason,Category"]
    for i in range(days):
        d = first + timedelta(i)
        for j in range(jams_a_day):
            rows.append(f"{d} {7 + 2 * j:02d}:00,{d} {7 + 2 * j:02d}:{18 + i % 4},Filler PLC cell,Filler line 1,"
                        "JAM,Bottle jam at infeed,Unplanned")
        if i < 2:
            rows.append(f"{d} 13:00,{d} 13:10,Cap press,Filler line 1,TRQ,Cap torque fault,Unplanned")
    return ("\n".join(rows) + "\n").encode()


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from store import make_engine

    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    eng = make_engine(url)
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
        for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def plant(engine, monkeypatch):
    from store import lines, machines, plants, tenant_session
    from api.routes import kpis, line_sim, projects
    from v3_harness import make_client, principal

    who_is = {}
    with engine.begin() as conn:
        for key in ("a", "b"):
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                               {"n": f"Try {key} {uuid.uuid4().hex[:6]}"}).scalar_one()
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            who_is[key] = principal(tenant=str(tid), user=str(uid), scopes=SCOPES)
    with tenant_session(engine, who_is["a"].tenant_id, who_is["a"].user_id) as s:
        line = lines.create(s, plants.create(s, "Sample plant").id, "Filler line 1")
        ids = {"line": str(line.id), "filler": str(machines.create(s, line.id, "Filler PLC cell").id),
               "press": str(machines.create(s, line.id, "Cap press").id)}
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    client, who = make_client(kpis.router, line_sim.router, projects.router)
    client.app.dependency_overrides[projects.get_projects_now] = lambda: datetime(2026, 12, 8, 9, tzinfo=timezone.utc)
    who.current = who_is["a"]
    return client, who, who_is, ids


def load(client, name: str, data: bytes) -> None:
    r = client.post("/kpis/import", files={"file": (name, data, "text/csv")})
    assert r.status_code == 200 and r.json()["matched_rows"] > 0, r.text


def test_try_keep_make_the_change_and_compare(plant):
    client, who, who_is, ids = plant
    load(client, "counts-before.csv", counts(date(2026, 11, 1), 14, 6800))
    load(client, "stops-before.csv", stops(date(2026, 11, 1), 14, 3))

    def ask(machine, **kw):
        body = {"machine_id": ids[machine], "kind": "fewer_stops", "end": BEFORE_END, "days": 14, **kw}
        return client.post(f"/lines/{ids['line']}/try-change", json=body)

    thin = ask("press").json()
    assert thin["estimate"] is None and [n["code"] for n in thin["missing"]] == ["few_stops"]

    r = ask("filler")
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["estimate"]["oee_points"]["p50"] > 0 and a["basis"]["production_days"] == 14
    assert a["basis"]["stops"] == 42 and a["basis"]["first_day"] == "2026-11-01"
    assert ask("filler").json()["estimate"] == a["estimate"]                  # same data, same answer

    kept = client.post(f"/lines/{ids['line']}/try-change/keep",
                       json={"run_id": a["run_id"], "title": "Fewer infeed jams", "owner_name": "Sam Sample"})
    assert kept.status_code == 201, kept.text
    pid = kept.json()["project_id"]
    before = client.get(f"/projects/{pid}/estimate").json()
    assert before["judged"] == "not_measured" and before["estimate"] == a["estimate"]

    load(client, "counts-after.csv", counts(date(2026, 11, 16), 14, 7300))
    load(client, "stops-after.csv", stops(date(2026, 11, 16), 14, 1))
    done = client.post(f"/projects/{pid}/status", json={"status": "done", "completed_on": "2026-11-15"})
    assert done.status_code == 200, done.text
    after = client.get(f"/projects/{pid}/estimate").json()
    assert after["measured"]["delta_points"] == done.json()["result"]["impact"]["delta_points"]
    assert after["judged"] in ("inside", "below", "above")
    assert after["estimate"] == a["estimate"]                                 # the estimate is not rewritten

    who.current = who_is["b"]
    assert client.get(f"/projects/{pid}/estimate").status_code == 404
    assert ask("filler").status_code == 404
    assert client.post(f"/lines/{ids['line']}/try-change/keep",
                       json={"run_id": a["run_id"], "title": "x", "owner_name": "y"}).status_code == 404
