"""Add a line, step by step (brief 196). The flow runs on a real Postgres (all migrations, RLS) and skips without
STORE_TEST_DATABASE_URL; validation is tested without a database. No network, no LLM.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from api.routes import line_setup as routes

REPO = Path(__file__).resolve().parents[3]
WRITE = frozenset({"plant:read", "plant:write"})
READ = frozenset({"plant:read"})


def test_validation_and_vendor_helpers_without_a_database():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    lid, sid = uuid.uuid4(), str(uuid.uuid4())
    assert c.put(f"/lines/{lid}/setup/stations", json={"stations": [{"name": ""}]}).status_code == 422
    assert c.put(f"/lines/{lid}/setup/basics", json={"step": 9}).status_code == 422
    assert c.post(f"/lines/{lid}/setup/machines", json={"name": "M", "station_id": sid, "criticality_class": "D"}).status_code == 422
    assert c.post(f"/lines/{lid}/setup/machines", json={"name": "M", "station_id": "nope"}).status_code == 422
    assert c.post(f"/lines/{lid}/setup/import", json={"rows": [{"station": "", "machine": "x"}]}).status_code == 422
    assert c.post(f"/lines/{lid}/setup/import", json={"rows": []}).status_code == 422
    assert c.patch(f"/machines/{lid}/setup", json={"name": None}).status_code == 422
    assert routes.full_vendor("rockwell") == "Rockwell Automation" and routes.full_vendor("Allen-Bradley") == "Rockwell Automation"
    assert routes.full_vendor("mitsubishi") == "Mitsubishi Electric" and routes.full_vendor("Krones AG") == "Krones AG"
    assert routes.full_vendor("  ") is None
    assert routes.clean_catalog(" 1756-l61 ") == "1756-L61" and routes.clean_catalog("") is None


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
            files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
        elif raw.execute("select to_regclass('public.line_setup')").fetchone()[0] is None:
            files = [REPO / "db" / "migrations" / "0196_line_setup.sql"]
        else:
            files = []
        for f in files:
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    out = {}
    with engine.begin() as conn:
        for name in ("a", "b"):
            t = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Setup tenant {name}"}).scalar_one()
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": t, "u": uid})
            out[name] = (str(t), str(uid))
    return out


@pytest.fixture
def client(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)

    def as_(name: str, scopes=WRITE):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=scopes)
        return c
    return as_


@pytest.fixture
def plant(engine, people):
    from store import plants, tenant_session

    t, u = people["a"]
    with tenant_session(engine, t, u) as s:
        return plants.create(s, f"Setup plant {uuid.uuid4().hex[:5]}")


def test_wizard_flow_create_stations_machines_finish(client, plant):
    c = client("a")
    r = c.post(f"/plants/{plant.id}/lines/setup", json={"name": "Line 7"})
    assert r.status_code == 201, r.text
    lid = r.json()["line_id"]
    assert r.json()["step"] == 1 and r.json()["ready"] is False

    r = c.put(f"/lines/{lid}/setup/basics", json={"name": "Line 7 - Packaging", "products": ["Water 500 ml"], "shift_pattern": "2x8",
                                                    "ideal_rate_per_min": 600, "planned_stops": [{"name": "Breaks", "minutes_per_shift": 30}],
                                                    "step": 2})
    assert r.status_code == 200, r.text
    assert r.json()["line_name"] == "Line 7 - Packaging" and r.json()["step"] == 2
    assert c.put(f"/lines/{lid}/setup/basics", json={"ideal_rate_per_min": -1}).status_code == 422

    r = c.put(f"/lines/{lid}/setup/stations", json={"stations": [{"name": "Filler", "is_bottleneck": True, "buffer_after": 40}, {"name": "Capper"}, {"name": "Labeler"}], "step": 3})
    assert r.status_code == 200, r.text
    st = r.json()["stations"]
    assert [s["name"] for s in st] == ["Filler", "Capper", "Labeler"] and st[0]["is_bottleneck"] is True
    filler, capper, labeler = (s["id"] for s in st)
    assert c.put(f"/lines/{lid}/setup/stations", json={"stations": [{"name": "A", "is_bottleneck": True}, {"name": "B", "is_bottleneck": True}]}).status_code == 422

    # rename + reorder keep the ids
    r = c.put(f"/lines/{lid}/setup/stations", json={"stations": [
        {"id": capper, "name": "Capper (new)"}, {"id": filler, "name": "Filler", "is_bottleneck": True}, {"id": labeler, "name": "Labeler"}]})
    assert [(s["id"], s["name"]) for s in r.json()["stations"]] == [(capper, "Capper (new)"), (filler, "Filler"), (labeler, "Labeler")]

    r = c.post(f"/lines/{lid}/setup/machines", json={"name": "Filler PLC", "station_id": filler, "vendor": "rockwell", "model": "L61",
                                                      "catalog_number": " 1756-l61 ", "serial": "S1", "install_year": 2014, "criticality_class": "A"})
    assert r.status_code == 201, r.text
    m1 = r.json()
    assert (m1["vendor"], m1["catalog_number"], m1["criticality_class"], m1["station_id"]) == ("Rockwell Automation", "1756-L61", "A", filler)
    r = c.post(f"/lines/{lid}/setup/machines", json={"name": "Filler 1", "station_id": filler})
    assert r.status_code == 201 and r.json()["position"] == 1                       # a station can hold several machines

    # not ready yet; the list says what is missing and where to fix it
    r = c.get(f"/lines/{lid}/setup").json()
    miss = {x["key"]: x for x in r["checklist"] if not x["done"]}
    assert miss["owner"]["step"] == "people" and miss["machine_details"]["step"] == "machines" and "empty_stations" in miss
    assert r["ready"] is True

    # a station that still has machines cannot be removed; renaming/reordering above kept the machines on it
    assert c.put(f"/lines/{lid}/setup/stations", json={"stations": [{"id": capper, "name": "Capper (new)"}, {"id": labeler, "name": "Labeler"}]}).status_code == 422
    # move a machine to another station, then change its details
    r = c.patch(f"/machines/{m1['id']}/setup", json={"station_id": capper, "model": "ControlLogix L61", "criticality_class": "B"})
    assert r.status_code == 200 and (r.json()["station_id"], r.json()["criticality_class"], r.json()["serial"]) == (capper, "B", "S1")

    r = c.put(f"/lines/{lid}/setup/people", json={"owner": {"name": "Olga Owner"}, "maintenance_lead": {"name": "Tom Tech"}, "step": 5})
    assert r.status_code == 200 and r.json()["people"]["owner"]["name"] == "Olga Owner"
    assert any(x["line_id"] == lid for x in [{"line_id": u["line_id"]} for u in c.get("/line-setups/unfinished").json()])
    r = c.post(f"/lines/{lid}/setup/finish")
    assert r.status_code == 200 and r.json()["finished_at"] is not None
    assert all(u["line_id"] != lid for u in c.get("/line-setups/unfinished").json())


def test_finish_needs_a_station_and_a_machine(client, plant):
    c = client("a")
    lid = c.post(f"/plants/{plant.id}/lines/setup", json={"name": "Empty line"}).json()["line_id"]
    r = c.post(f"/lines/{lid}/setup/finish")
    assert r.status_code == 422 and "Stations" in r.text


def test_import_sample_and_template_copy(client, plant):
    c = client("a")
    lid = c.post(f"/plants/{plant.id}/lines/setup", json={"name": "Imported"}).json()["line_id"]
    r = c.post(f"/lines/{lid}/setup/import", json={"rows": [
        {"station": "Filler", "machine": "Filler 1", "vendor": "Siemens AG", "catalog_number": "6es7 315-2eh14-0ab0", "criticality_class": "A", "bottleneck": True},
        {"station": "filler", "machine": "Filler 2"}, {"station": "Capper", "machine": "Capper 1", "install_year": 2019}]})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["added"] == 3 and [s["name"] for s in got["setup"]["stations"]] == ["Filler", "Capper"]
    assert [len(s["machines"]) for s in got["setup"]["stations"]] == [2, 1] and got["setup"]["stations"][0]["is_bottleneck"]
    assert got["setup"]["stations"][0]["machines"][0]["catalog_number"] == "6ES7315-2EH14-0AB0"

    sample = c.post(f"/plants/{plant.id}/lines/setup", json={"name": "Sample line"}).json()["line_id"]
    r = c.post(f"/lines/{sample}/setup/import", json={"sample": True}).json()
    assert r["setup"]["sample"] is True and r["added"] == 7 and r["setup"]["basics"]["shift_pattern"] == "2x8"
    assert [s["name"] for s in r["setup"]["stations"]][:2] == ["Depalletizer", "Filler"]

    copy = c.post(f"/plants/{plant.id}/lines/setup", json={"name": "Copy of sample", "copy_from_line_id": sample})
    assert copy.status_code == 201, copy.text
    cp = copy.json()
    assert cp["line_id"] != sample and cp["sample"] is False and cp["people"] == {}
    assert [s["name"] for s in cp["stations"]] == [s["name"] for s in r["setup"]["stations"]]
    assert sum(len(s["machines"]) for s in cp["stations"]) == 7
    assert all(m["serial"] is None for s in cp["stations"] for m in s["machines"])        # serials are not copied
    assert any(s["is_bottleneck"] for s in cp["stations"])
    src = c.get(f"/lines/{sample}/setup").json()                                            # the template is untouched
    assert sum(len(s["machines"]) for s in src["stations"]) == 7 and src["stations"][1]["machines"][0]["serial"]


def test_other_tenants_see_nothing(client, plant):
    lid = client("a").post(f"/plants/{plant.id}/lines/setup", json={"name": "Private line"}).json()["line_id"]
    b = client("b")
    assert b.get(f"/lines/{lid}/setup").status_code == 404
    assert b.put(f"/lines/{lid}/setup/basics", json={"products": ["x"]}).status_code == 404
    assert b.post(f"/lines/{lid}/setup/import", json={"sample": True}).status_code == 404
    assert all(u["line_id"] != lid for u in b.get("/line-setups/unfinished").json())
