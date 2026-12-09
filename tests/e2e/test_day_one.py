"""E2E (brief 118): results on day one from the plant's messy CMMS export, as it is. Nothing cleaned by hand.

Two scenarios:
  * always (CI): the ugly synthetic files (a CMMS CSV with report titles, a page break, duplicated rows, mixed
    dates, Excel serials, mixed downtime units and free-text machine names; a semicolon Windows-1252 spares
    sheet; their XLSX cousins with merged cells) go through the real tolerant readers, the real machine
    matcher, ``rules.repeat_faults`` and ``rules.line_health`` -> the day-one report shows the repeat faults
    with hours and cost and the discontinued parts with no spare, every number cited to file rows.
  * with STORE_TEST_DATABASE_URL: the same through the API on Postgres with RLS (migration 0050): a line with
    a PLC project -> one upload of the messy XLSX export and spares sheet -> day-one report -> a person
    confirms an alias and a suggested failure code -> the next upload reuses both -> another tenant sees none.
Synthetic files only. No network, no LLM; nothing is written to a PLC, robot, HMI or CMMS.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures" / "messy"
L5X = ROOT / "packages" / "parser" / "tests" / "fixtures" / "sample_controller.L5X"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

TODAY = date(2026, 12, 8)
SRC = "https://example.test/lifecycle/synthetic-pilot"   # same record as brief 107's e2e: the catalog is shared
LIFECYCLE = {"1756-ENBT": "discontinued", "1756-L61": "end_of_life", "1756-IB16": "active"}
MACHINES = (("m-r4", "Robot 4"), ("m-r5", "Robot 5"), ("m-f1", "Filler 1"), ("m-c2", "Conveyor 2"))


# ---- always: the ugly files -> day-one report ----------------------------------------------------------

def _line():
    from parser import parse_l5x
    from rules import line_health as lh

    plc = parse_l5x(L5X.read_bytes())
    devices = {f"d{i}": d for i, d in enumerate(plc.devices)}
    parts = [lh.PartIn(device_id=k, machine_id="m-f1", machine="Filler 1", device_name=d.name,
                       catalog_number=d.catalog_number, lifecycle_status=LIFECYCLE.get(d.catalog_number, "unknown"),
                       lifecycle_source=SRC if d.catalog_number in LIFECYCLE else None, spares_on_shelf=None)
             for k, d in devices.items()]
    return [lh.MachineIn(i, n) for i, n in MACHINES], parts, devices


@pytest.mark.parametrize("cmms,spares", [("cmms_export_ugly.csv", "spares_ugly.csv"),
                                         ("cmms_export_ugly.xlsx", "spares_ugly.xlsx")])
def test_ugly_files_to_day_one_report(cmms, spares):
    from parser.messy import read_messy_spares, read_messy_work_orders

    from api.routes.day_one import build_day_one, day_one_out

    machines, parts, devices = _line()
    orders = read_messy_work_orders((FIX / cmms).read_bytes(), cmms)          # bytes as exported
    sheet = read_messy_spares((FIX / spares).read_bytes(), spares, installed=[p.catalog_number for p in parts])
    d = build_day_one(line="Line 2", as_of=TODAY, cost_per_hour=25_000, cost_source="Plant finance",
                      machines=machines, parts=parts, devices=devices, provided=frozenset({"plc"}), orders=orders,
                      spares=sheet)
    r = d.report
    # parts with no spare: the discontinued Ethernet bridge (0 on the shelf, or no quantity at all)
    assert (r.obsolete.installed, r.obsolete.no_spare) == (2, 1)
    assert r.obsolete.rows[0].catalog_number == "1756-ENBT"
    # repeat faults with hours and cost, cited to rows of the file
    top = r.faults.rows[0]
    if cmms.endswith(".csv"):
        assert (top.machine, top.label, top.occurrences, top.hours_lost, top.cost) == (
            "Robot 4", "SRVO-062", 3, 5.0, 125_000)
        assert r.history.days == 64 and not r.history.enough                     # says the baseline is short
        assert [m.raw for m in d.review] == ["Ghost Wrapper", "Conv 2 infeed"]
    else:
        assert (top.machine, top.label, top.occurrences, top.hours_lost, top.cost) == (
            "Robot 4", "COMMLOSS", 3, 3.5, 87_500)                              # "Robot 04", merged down 3 rows
        assert r.history.days == 129 and r.history.enough
        assert d.review == []
    assert all(e in d.labels for e in top.evidence)
    assert r.headline.template_id == "obsolete_no_spare_and_faults"
    out = day_one_out(d, line_id=uuid.uuid4(), plant="Synthetic Foods")
    assert out.parts.no_spare == 1 and out.faults.rows[0].cost == top.cost and out.more_data


# ---- with a database: one upload through the API -----------------------------------------------------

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
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0050_failure_codes.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    from sqlalchemy import text

    out = []
    with engine.begin() as conn:
        for name in ("Messy data plant", "Other company"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


SCOPES = frozenset({"plant:read", "plant:write", "ingest:write", "inventory:write", "review:write"})


def test_one_upload_through_the_api(engine, tenants, monkeypatch):
    from parser import parse_l5x
    from store import catalog, devices, documents, service_session, tenant_session
    from v3_harness import make_client, principal

    from api.routes import day_one, machines, plants

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(plants.router, machines.router, day_one.router)
    c.app.dependency_overrides[day_one.get_day_one_today] = lambda: TODAY
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=SCOPES)
    with service_session(engine) as s:
        for cat, status in LIFECYCLE.items():
            catalog.record_lifecycle(s, manufacturer="Rockwell Automation", catalog_number=cat, status=status,
                                     source_url=SRC)

    # a line with its machines and its PLC project (what the ingest job stores)
    tag = uuid.uuid4().hex[:6]
    plant = c.post("/plants", json={"name": f"Synthetic Foods {tag}"}).json()["id"]
    line = c.post(f"/plants/{plant}/lines", json={"name": "Line 2"}).json()["id"]
    ms = {n: c.post(f"/lines/{line}/machines", json={"name": n}).json()["id"] for _, n in MACHINES}
    with tenant_session(engine, *tenants[0]) as s:
        doc = documents.create(s, "l5x", "sample_controller.L5X", uuid.uuid4().hex * 2, 10, f"ref-{tag}")
        devices.upsert_from_ingest(s, uuid.UUID(ms["Filler 1"]), doc.id, parse_l5x(L5X.read_bytes()).devices)

    # one upload of the files as the plant exported them
    files = {"work_orders": ("cmms_export_ugly.csv", (FIX / "cmms_export_ugly.csv").read_bytes(), "text/csv"),
             "spares": ("Stock list.xlsx", (FIX / "spares_ugly.xlsx").read_bytes(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    r = c.post(f"/lines/{line}/day-one", files=files)
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["parts"]["installed"], d["parts"]["no_spare"]) == (2, 1)
    assert d["parts"]["rows"][0]["catalog_number"] == "1756-ENBT"
    f = d["faults"]["rows"][0]
    assert (f["machine"], f["label"], f["occurrences"], f["hours_lost"], f["cost"]) == (
        "Robot 4", "SRVO-062", 3, 5.0, 125000)
    assert sorted(d["labels"][e] for e in f["evidence"]) == [
        "cmms_export_ugly.csv row 6, WO 10045", "cmms_export_ugly.csv row 7, WO 10032",
        "cmms_export_ugly.csv row 8, WO 10011"]
    assert "64 days" in d["history"]["text"]
    assert d["files"]["work_orders"]["duplicate_rows"] == 1 and d["files"]["spares"]["merged_cells"] == 2
    assert {m["key"] for m in d["more_data"]} >= {"machines", "history", "failure_codes"}

    # a person settles the short review list once
    conv = next(m for m in d["machines_review"] if m["raw"] == "Conv 2 infeed")
    assert conv["candidates"][0]["machine"] == "Conveyor 2"
    assert c.post(f"/lines/{line}/machine-aliases", json={"raw_name": conv["raw"],
                                                         "machine_id": conv["candidates"][0]["machine_id"]}
                  ).status_code == 201
    film = next(s for s in d["suggestions"] if s["pattern"] == "break film")
    assert c.post(f"/failure-codes/{film['id']}/confirm", json={}).json()["code"] == "FILM-BREAK"

    d2 = c.post(f"/lines/{line}/day-one", files=files).json()
    labels = {(x["machine"], x["label"]) for x in d2["faults"]["rows"]}
    assert ("Conveyor 2", "F4") in labels and ("Ghost Wrapper", "FILM-BREAK") in labels
    assert [m["raw"] for m in d2["machines_review"]] == ["Ghost Wrapper"]

    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=SCOPES)
    assert c.post(f"/lines/{line}/day-one", files=files).status_code == 404
    assert c.get(f"/lines/{line}/machine-aliases").status_code == 404
