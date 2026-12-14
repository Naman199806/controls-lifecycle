"""E2E (brief 197): a complete record for every machine, filled in fast and traceable.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). Synthetic data only. The router is
mounted on a local app (api.main is lead-owned; see the PR's integration notes). Nothing is read from a PLC.

1. Filler 1 (critical) and Filler 2 (its twin) are on a line with empty records.
2. Erin types Filler 1's nameplate, imports 3 fault codes (one row repeated), links a manual and a PLC backup
   reference, and names the OEM and the internal owner. Every change is logged with her name; the firmware change
   is tagged so "What changed" can show it.
3. Sam copies Filler 1's record to Filler 2: vendor, model, firmware, documents, contacts and codes arrive; the serial
   number and year do not. Filler 2 keeps its own fault code meaning.
4. The line view lists critical machines first with their records; another tenant sees none of it.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
WRITE = frozenset({"plant:read", "plant:write"})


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
        if raw.execute("select to_regclass('public.machine_record')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0080_machine_record.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


@pytest.fixture(scope="module")
def people(engine):
    out = {}
    with engine.begin() as conn:
        for name in ("plant", "other"):
            t = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Record e2e {name}"}).scalar_one()
            u = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": t, "u": u})
            out[name] = (str(t), str(u))
    return out


def test_fill_copy_trace_and_line_view(engine, people, monkeypatch):
    from api.routes import machine_record as routes
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)

    def as_(name):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=WRITE)
        return c

    with tenant_session(engine, *people["plant"]) as s:
        ln = lines.create(s, plants.create(s, "Record e2e plant").id, "Filler line 1")
        f1 = str(machines.create(s, ln.id, "Filler 1", criticality=5).id)
        f2 = str(machines.create(s, ln.id, "Filler 2", criticality=2).id)
    c = as_("plant")

    # 1-2: Erin fills Filler 1
    assert c.get(f"/machines/{f1}/record").json()["documents"] == []
    r = c.patch(f"/machines/{f1}/record", json={
        "your_name": "Erin Walsh", "vendor": "Krones", "model": "Modulfill", "catalog_number": "MF-4412", "serial_number": "SN-F1",
        "year_built": 2016, "voltage": "480 V", "controller": "ControlLogix 5580", "firmware": "V33.011",
        "contacts": [{"role": "oem", "name": "Krones service", "phone": "555-0142"}, {"role": "internal_owner", "name": "Erin Walsh"}]})
    assert r.status_code == 200, r.text
    r = c.post(f"/machines/{f1}/record/fault-codes", json={"your_name": "Erin Walsh", "items": [
        {"code": "F-231", "meaning": "Infeed jam", "usual_fix": "Clean the photo-eye", "source": "Manual p.88"},
        {"code": "F-310", "meaning": "Capper torque high"},
        {"code": "F-231", "meaning": "Infeed jam (photo-eye)", "source": "Manual p.88"}]})
    assert (r.json()["added"], r.json()["updated"]) == (2, 0)
    c.post(f"/machines/{f1}/record/documents", json={"your_name": "Erin Walsh", "kind": "manual", "title": "Operator manual", "link": "https://example.com/f.pdf"})
    c.post(f"/machines/{f1}/record/documents", json={"your_name": "Erin Walsh", "kind": "plc_backup", "title": "PLC backup", "reference": r"\\plant-srv\backups\filler1"})
    c.patch(f"/machines/{f1}/record", json={"your_name": "Sam Cole", "firmware": "V33.015"})
    log = c.get(f"/machines/{f1}/record/changes").json()
    fw = [x for x in log if x["field"] == "firmware"]
    assert [(x["old_value"], x["new_value"], x["changed_by_name"], x["kind"]) for x in fw] == [("V33.011", "V33.015", "Sam Cole", "firmware"), (None, "V33.011", "Erin Walsh", "firmware")]
    assert any(x["kind"] == "plc_program" and x["changed_by_name"] == "Erin Walsh" for x in log)

    # 3: copy to the twin, which already has its own meaning for F-231
    c.patch(f"/machines/{f2}/record", json={"serial_number": "SN-F2"})
    c.post(f"/machines/{f2}/record/fault-codes", json={"items": [{"code": "F-231", "meaning": "Own words"}]})
    r = c.post(f"/machines/{f2}/record/copy", json={"your_name": "Sam Cole", "source_machine_id": f1}).json()
    assert (r["vendor"], r["firmware"], r["serial_number"], r["year_built"]) == ("Krones", "V33.015", "SN-F2", None)
    assert {d["kind"] for d in r["documents"]} == {"manual", "plc_backup"} and len(r["contacts"]) == 2
    assert {f["code"]: f["meaning"] for f in r["fault_codes"]} == {"F-231": "Own words", "F-310": "Capper torque high"}

    # 4: the line view (critical first) and isolation
    rec = c.get(f"/lines/{ln.id}/machine-records").json()
    assert [m["name"] for m in rec] == ["Filler 1", "Filler 2"] and rec[0]["record"]["serial_number"] == "SN-F1"
    other = as_("other")
    assert other.get(f"/machines/{f1}/record").status_code == 404
    assert other.get(f"/lines/{ln.id}/machine-records").status_code == 404
