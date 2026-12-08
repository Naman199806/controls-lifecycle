"""E2E (brief 70): a whole machine's risk through the API, next to a PLC cell whose scores do not move.

Scenario 1 (in-memory store stand-ins from services/api/tests): plant -> compressor created with category,
oem and model (then corrected with PATCH) -> storeroom CSV -> CMMS work orders -> the compressor model's
confirmed lifecycle and its manual's confirmed key parts -> POST /machines/{id}/risk/refresh -> GET returns
the machine score (cited factors) and its parts. A PLC cell in the same plant keeps its device-only scores.

Scenario 2 (real Postgres via STORE_TEST_DATABASE_URL or a testcontainer; skips otherwise): the same refresh
code path over the real store: `equipment` catalog part + lifecycle, confirmed manual rows, work orders.

Read-only toward plant systems; synthetic data only; no LLM, no network.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)
GA37_SRC = "https://vendor.example.com/compressors/ga37/lifecycle"
FILTER_SRC = "https://vendor.example.com/parts/1613-6105-00"
SEP_SRC = "https://vendor.example.com/parts/1622-0655-00"

WORK_ORDERS = (
    "Ticket,Opened,Machine,Kind,Minutes down\n"
    "C-101,2025-03-02,Main air compressor,repair,240\n"
    "C-103,2026-02-20,Main air compressor,preventive,300\n"
    "C-104,2026-06-01,Main air compressor,breakdown,600\n"
    "C-105,2023-01-05,Main air compressor,repair,999\n"
).encode()
WO_MAP = ('{"external_id":"Ticket","opened_at":"Opened","asset_ref":"Machine","type":"Kind",'
          '"downtime_minutes":"Minutes down"}')


@pytest.fixture
def flow(monkeypatch, tmp_path):
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store
    from worker import deps
    from worker import jobs as worker_jobs
    from worker.app import app as celery_app
    from worker.local import dispatch

    from api.routes import jobs, machine_ingest, machines, plants, risk, storerooms_v3, work_orders
    from documents_fake import install_fake_documents
    from risk_fake import install_fake_risk
    from v3_harness import install_fake_store, make_client

    db = install_fake_store(monkeypatch)
    fakes = install_fake_risk(monkeypatch, db)
    install_fake_documents(monkeypatch)
    monkeypatch.setattr(worker_jobs, "_store_engine", lambda: object())
    old_eager = celery_app.conf.task_always_eager
    celery_app.conf.task_always_eager = True
    set_store(MemoryJobStore())
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(tmp_path))
    client, _ = make_client(plants.router, machines.router, machine_ingest.router, jobs.router,
                            storerooms_v3.router, work_orders.router, risk.router)
    client.app.dependency_overrides[risk.get_risk_clock] = lambda: (lambda: AS_OF)
    yield client, fakes
    deps.configure()
    set_store(None)
    set_dispatcher(None)
    celery_app.conf.task_always_eager = old_eager


def test_compressor_scored_as_a_whole_machine_through_the_api(flow):
    c, fakes = flow
    pid = c.post("/plants", json={"name": "Akron Assembly"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Utilities"}).json()["id"]
    made = c.post(f"/lines/{lid}/machines", json={"name": "Main air compressor", "criticality": 4,
                                                   "downtime_cost_per_hour": 15000, "category": "compressor",
                                                   "oem": "Atlas Copco", "model": "GA30"})
    assert made.status_code == 201, made.text
    mid = made.json()["id"]
    fixed = c.patch(f"/machines/{mid}", json={"model": "GA37"}).json()       # a person corrects the model
    assert (fixed["category"], fixed["oem"], fixed["model"]) == ("compressor", "Atlas Copco", "GA37")
    assert c.post(f"/lines/{lid}/machines", json={"name": "Robot", "category": "teleporter"}).status_code == 422

    # A PLC cell next to it, scored through its devices only.
    plc = c.post(f"/lines/{lid}/machines", json={"name": "Filler PLC cell", "criticality": 4,
                                                  "category": "plc_cell"}).json()["id"]
    job = c.post(f"/machines/{plc}/ingest",
                 files={"file": ("sample_controller.L5X", (FIXTURES / "sample_controller.L5X").read_bytes())})
    assert c.get(f"/jobs/{job.json()['job_id']}").json()["state"] == "succeeded"
    plc_before = c.post(f"/machines/{plc}/risk/refresh").json()

    # Confirmed facts: the compressor model's lifecycle and its manual's key spare parts (review queue).
    fakes.catalog.equipment("Atlas Copco", "GA37", "active_mature", GA37_SRC)
    fakes.risk.confirm_manual_part(mid, "Atlas Copco", "1613-6105-00", "Air filter element")
    fakes.risk.confirm_manual_part(mid, "Atlas Copco", "1622-0655-00", "Oil separator")
    fakes.catalog.record("Atlas Copco", "1613-6105-00", None, "active", FILTER_SRC)
    fakes.catalog.record("Atlas Copco", "1622-0655-00", None, "discontinued", SEP_SRC)

    sid = c.post(f"/plants/{pid}/storerooms", json={"name": "Main crib"}).json()["id"]
    crib = b"Part Number,Mfr,On Hand\n1622-0655-00,Atlas Copco,1\n"
    assert c.put(f"/storerooms/{sid}/items", files={"file": ("crib.csv", crib, "text/csv")}).status_code == 200
    imp = c.post("/work-orders/import", files={"file": ("cmms-export.csv", WORK_ORDERS, "text/csv")},
                 data={"format": "generic", "column_map": WO_MAP})
    assert imp.status_code == 200 and imp.json()["matched_rows"] == 4, imp.text

    ref = c.post(f"/machines/{mid}/risk/refresh")
    assert ref.status_code == 200, ref.text
    eq = ref.json()["equipment"]
    f = {x["name"]: x for x in eq["factors"]}
    assert eq["lifecycle_status"] == "active_mature" and GA37_SRC in f["lifecycle"]["reason"]
    assert {k["catalog_number"]: k["qty_on_shelf"] for k in eq["key_parts"]} == {"1613-6105-00": 0, "1622-0655-00": 1}
    assert FILTER_SRC in f["key_parts"]["reason"] and SEP_SRC in f["key_parts"]["reason"]
    assert eq["failures"] == 2 and eq["failure_downtime_minutes"] == 840
    assert "cmms-export.csv row" in f["failure_frequency"]["reason"]
    # lifecycle 10 + key parts (5 + 3) + downtime 5 + failures 5 + failure downtime 5 = 33; x1.2 = 39.6 -> 40
    assert eq["score"] == 40 and eq["band"] == "medium"
    assert sum(x["points"] for x in eq["factors"]) == eq["score"]

    got = c.get(f"/machines/{mid}/risk").json()
    assert got == ref.json() and got["machine"]["device_count"] == 0

    # The PLC cell: no machine-level score, and its device scores did not move.
    plc_after = c.post(f"/machines/{plc}/risk/refresh").json()
    assert plc_after["equipment"] is None
    assert [(x["device_name"], x["score"]) for x in plc_after["scores"]] == \
        [(x["device_name"], x["score"]) for x in plc_before["scores"]]
    assert {k: v for k, v in plc_after.items() if k not in ("computed_at", "storeroom_ids", "spares_checked",
                                                            "scores", "machine")} == \
        {k: v for k, v in plc_before.items() if k not in ("computed_at", "storeroom_ids", "spares_checked",
                                                          "scores", "machine")}


# --------------------------------------------------------------------------- real Postgres

from test_equipment_risk import GRANTS, SUPABASE_SHIM, _psycopg  # noqa: E402  (same shim as brief 65)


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
        raw.execute(SUPABASE_SHIM)
        if conn.exec_driver_sql("select to_regclass('public.tenant')").scalar() is None:
            for f in sorted(MIGRATIONS.glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
        raw.execute(GRANTS)
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def test_refresh_over_the_real_store(engine):
    from sqlalchemy import text

    from api.routes import risk as risk_routes
    from store import (EvidenceIn, catalog, documents, extractions, lines, machines, plants, risk_scores,
                       service_session, storeroom, tenant_session, work_orders)
    from parser import StoreroomItem

    tag = uuid.uuid4().hex[:6].upper()
    model, filt = f"GA37-{tag}", f"1613-{tag}"
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Equipment API e2e') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    with service_session(engine) as s:
        catalog.record_equipment_lifecycle(s, manufacturer="Atlas Copco", model=model, status="end_of_life",
                                           source_url=GA37_SRC)
        filt_id = catalog.ensure_part(s, "Atlas Copco", filt, category="consumable")
        catalog.record_lifecycle(s, manufacturer="Atlas Copco", catalog_number=filt, status="discontinued",
                                 source_url=FILTER_SRC)

    with tenant_session(engine, tid, uid) as s:
        plant = plants.create(s, "Akron Assembly")
        line = lines.create(s, plant.id, "Utilities")
        m = machines.create(s, line.id, f"Compressor {tag}", criticality=4, category="compressor")
        m = machines.update(s, m.id, oem="Atlas Copco", model=model)
        doc = documents.create(s, "manual", "ga37.pdf", uuid.uuid4().hex * 2, 100, f"ref-{uuid.uuid4().hex}")
        x = extractions.propose(
            s, source_kind="manual_pdf", target_table="machine_spare_part", source_document_id=doc.id,
            payload={"machine_id": str(m.id), "part_number": filt, "catalog_number": filt, "series": None,
                     "page": 7, "origin": "rule", "description": "Air filter element"},
            confidence=0.95, model=None,
            evidence=[EvidenceIn("text_span", {"document_id": str(doc.id), "page": 7, "line": 3}, f"1 {filt}")])
        extractions.confirm(s, x.id, s.user_id, target_id=filt_id)
        room = storeroom.create(s, "Main crib", plant_id=plant.id)
        storeroom.replace_items(s, room.id, [StoreroomItem(
            catalog_number=filt, raw_catalog_number=filt, series=None, description=None, manufacturer="Atlas Copco",
            qty_on_hand=2, bin_location="A1", min_qty=None, unit_cost=None)])
        work_orders.import_csv(s, f"Ticket,Opened,Machine,Kind,Minutes down\n{tag}-1,2026-06-01,Compressor {tag},"
                                  f"repair,600\n".encode(), "cmms.csv",
                               column_map={"external_id": "Ticket", "opened_at": "Opened", "asset_ref": "Machine",
                                           "type": "Kind", "downtime_minutes": "Minutes down"})

        out = risk_routes._refresh(s, m.id, None, AS_OF)
        saved = risk_scores.latest(s, m.id)

    eq = out.equipment
    assert eq is not None and eq.lifecycle_status == "end_of_life" and eq.lifecycle_source_url == GA37_SRC
    assert [(k.catalog_number, k.lifecycle_status, k.qty_on_shelf) for k in eq.key_parts] == [
        (filt, "discontinued", 2)]
    assert eq.failures == 1 and eq.failure_downtime_minutes == 600
    reasons = {f.name: f.reason for f in eq.factors}
    assert GA37_SRC in reasons["lifecycle"] and FILTER_SRC in reasons["key_parts"]
    assert saved is not None and saved.score == eq.score and saved.components["equipment"]["score"] == eq.score
    assert risk_routes._from_saved(m.id, saved).equipment == eq
