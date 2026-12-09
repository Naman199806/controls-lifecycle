"""Day-one routes (brief 118) on a real Postgres with RLS: one upload of the ugly CMMS export and spares sheet
-> day-one report; a person confirms an alias and a failure code -> the next upload reuses both; another
tenant sees none of it.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise. Data is synthetic.
"""
from __future__ import annotations

import os
import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "tests" / "fixtures" / "messy"
L5X = REPO / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"
TODAY = date(2026, 12, 8)
SRC = "https://example.test/lifecycle/synthetic-day-one"
LIFECYCLE = {"1756-ENBT": "discontinued", "1756-L61": "end_of_life", "1756-IB16": "active"}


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
        if raw.execute("select to_regclass('public.failure_code_map')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0050_failure_codes.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Day one plant", "Other company"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "review:write"})


@pytest.fixture
def api(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import day_one

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(day_one.router)
    c.app.dependency_overrides[day_one.get_day_one_today] = lambda: TODAY
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=SCOPES)
    return c, who


@pytest.fixture
def line(engine, tenants):
    from parser import parse_l5x
    from store import catalog, devices, documents, lines, machines, plants, service_session, tenant_session

    with service_session(engine) as s:
        for cat, status in LIFECYCLE.items():
            catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number=cat, status=status,
                                     source_url=SRC)
    tid, uid = tenants[0]
    tag = uuid.uuid4().hex[:6]
    with tenant_session(engine, tid, uid) as s:
        p = plants.create(s, f"Synthetic Foods {tag}")
        ln = lines.create(s, p.id, "Line 2")
        ms = {n: machines.create(s, ln.id, n) for n in ("Robot 4", "Robot 5", "Filler 1", "Conveyor 2")}
        doc = documents.create(s, "l5x", "sample_controller.L5X", uuid.uuid4().hex * 2, 10, f"ref-{tag}")
        devices.upsert_from_ingest(s, ms["Filler 1"].id, doc.id, parse_l5x(L5X.read_bytes()).devices)
    return str(ln.id), {n: str(m.id) for n, m in ms.items()}


def _files():
    return {"work_orders": ("cmms_export_ugly.csv", (FIX / "cmms_export_ugly.csv").read_bytes(), "text/csv"),
            "spares": ("spares_ugly.csv", (FIX / "spares_ugly.csv").read_bytes(), "text/csv")}


def test_one_upload_to_day_one_report_then_reuse(api, line, tenants):
    from v3_harness import principal

    c, who = api
    line_id, ms = line
    r = c.post(f"/lines/{line_id}/day-one", files=_files())
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["parts"]["installed"], d["parts"]["no_spare"]) == (2, 1)
    assert d["parts"]["rows"][0]["catalog_number"] == "1756-ENBT"
    assert d["parts"]["rows"][0]["lifecycle_source"] == SRC
    assert [(f["machine"], f["label"], f["occurrences"], f["hours_lost"], f["cost"]) for f in d["faults"]["rows"]] == [
        ("Robot 4", "SRVO-062", 3, 5.0, 125000), ("Filler 1", "comms loss hmi", 3, 2.25, 56250),
        ("Ghost Wrapper", "film break", 2, 0.5, 12500)]
    assert d["faults"]["rows"][0]["machine_id"] == ms["Robot 4"]
    assert d["labels"]["work_order:r6"] == "cmms_export_ugly.csv row 6, WO 10045"
    assert d["headline"]["template_id"] == "obsolete_no_spare_and_faults"
    assert d["history"]["days"] == 64 and d["history"]["enough"] is False
    assert [m["raw"] for m in d["machines_review"]] == ["Ghost Wrapper", "Conv 2 infeed"]
    assert d["machines_review"][0]["impact_cost"] == 12500
    sug = {s["pattern"]: s for s in d["suggestions"]}
    assert set(sug) == {"comms hmi loss", "break film"} and all(s["id"] for s in sug.values())
    listed = {e["pattern"] for e in c.get("/failure-codes", params={"source": "suggested"}).json()["items"]}
    assert {"comms hmi loss", "break film"} <= listed

    # a person settles the review list once: an alias and a failure code
    a = c.post(f"/lines/{line_id}/machine-aliases", json={"raw_name": "Conv 2 infeed",
                                                         "machine_id": ms["Conveyor 2"]})
    assert a.status_code == 201 and a.json()["normalised"] == "conveyor 2 infeed"
    ok = c.post(f"/failure-codes/{sug['comms hmi loss']['id']}/confirm", json={"code": "HMI-COMMS"})
    assert ok.status_code == 200 and ok.json()["source"] == "confirmed"

    d2 = c.post(f"/lines/{line_id}/day-one", files=_files()).json()
    rows = {(f["machine"], f["label"]): f for f in d2["faults"]["rows"]}
    assert rows[("Conveyor 2", "F4")]["occurrences"] == 2            # alias reused: the drive fault repeats
    assert rows[("Filler 1", "HMI-COMMS")]["basis"] == "failure_code_map"
    assert [m["raw"] for m in d2["machines_review"]] == ["Ghost Wrapper"]
    assert any(m["raw"] == "Conv 2 infeed" and m["status"] == "alias" for m in d2["machines_applied"])

    # another tenant sees none of it
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=SCOPES)
    assert c.post(f"/lines/{line_id}/day-one", files=_files()).status_code == 404
    assert c.get(f"/lines/{line_id}/machine-aliases").status_code == 404
    assert c.post(f"/lines/{line_id}/machine-aliases", json={"raw_name": "x", "machine_id": ms["Robot 4"]}
                  ).status_code == 404
    assert c.delete(f"/machine-aliases/{a.json()['id']}").status_code == 404
    assert c.post(f"/failure-codes/{sug['break film']['id']}/confirm", json={}).status_code == 404
    assert all(e["pattern"] not in sug for e in c.get("/failure-codes").json()["items"])


def test_codes_added_by_hand_and_removed(api):
    c, _ = api
    tag = "z" + uuid.uuid4().hex[:6]
    e = c.post("/failure-codes", json={"pattern": f"Torque head jam {tag}", "code": "torque-jam"})
    assert e.status_code == 201 and e.json()["code"] == "TORQUE-JAM" and e.json()["source"] == "confirmed"
    assert c.delete(f"/failure-codes/{e.json()['id']}").status_code == 204
    assert c.delete(f"/failure-codes/{e.json()['id']}").status_code == 404
    assert c.post("/failure-codes", json={"pattern": "!!!", "code": "X"}).status_code == 422


def test_alias_needs_a_machine_of_this_line(api, line, engine, tenants):
    from store import lines, machines, plants, tenant_session

    c, _ = api
    line_id, _ms = line
    with tenant_session(engine, *tenants[0]) as s:
        other = machines.create(s, lines.create(s, plants.create(s, "Other plant").id, "Line 9").id, "Robot 4")
    r = c.post(f"/lines/{line_id}/machine-aliases", json={"raw_name": "Rbt 4", "machine_id": str(other.id)})
    assert r.status_code == 422
    r = c.post(f"/lines/{line_id}/machine-aliases", json={"raw_name": "Rbt 4", "machine_id": str(uuid.uuid4())})
    assert r.status_code == 404
