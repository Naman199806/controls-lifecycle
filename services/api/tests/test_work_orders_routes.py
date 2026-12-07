"""Work-order routes (brief 53) on an in-memory store: upload, preview, lists, manual match, scopes, jobs.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app.
DB-backed behaviour of store.work_orders is covered in test_work_orders_db.py.
"""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest
import store
from work_orders_fake import FakeWorkOrders

from api.routes import work_orders as wo_routes

from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal

FIX = Path(__file__).resolve().parents[3] / "packages" / "parser" / "tests" / "fixtures"
MAXIMO = (FIX / "workorders_maximo.csv").read_bytes()
GENERIC = (FIX / "workorders_generic.csv").read_bytes()
GENERIC_MAP = {"external_id": "Ticket", "opened_at": "Opened", "closed_at": "Closed", "asset_ref": "Machine",
               "part_ref": "Part", "description": "Notes", "type": "Kind", "downtime_minutes": "Minutes down"}


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    repo = FakeWorkOrders(db)
    monkeypatch.setattr(store, "work_orders", repo, raising=False)
    client, who = make_client(wo_routes.router)
    return client, who, db, repo


def seed_machine(db, name, tenant=None):
    from v3_harness import FakeSession, TENANT_A, USER_A
    s = FakeSession(tenant or TENANT_A, USER_A)
    return db.insert(s, "machine", line_id=uuid4(), name=name, criticality=3, downtime_cost_per_hour=None)


def upload(client, path, data, name="wo.csv", **fields):
    form = {k: (json.dumps(v) if isinstance(v, dict) else str(v)) for k, v in fields.items()}
    return client.post(path, files={"file": (name, data, "text/csv")}, data=form)


# ---- preview -----------------------------------------------------------------------------

def test_preview_detects_format_and_shows_first_rows(env):
    client, *_ = env
    r = upload(client, "/work-orders/preview", MAXIMO)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["detected_format"] == body["format"] == "maximo" and not body["needs_mapping"]
    assert body["rows"][0]["row_number"] == 2 and body["rows"][0]["WONUM"] == "WO-1001"
    assert body["total_rows"] == 8 and body["valid_rows"] == 4
    assert {x["row"] for x in body["rejected"]} == {5, 6, 7, 8}
    assert body["column_map"]["asset_ref"] == "ASSETNUM"
    assert {f["name"] for f in body["formats"]} == {"maximo", "sap_pm", "fiix", "generic"}


def test_preview_generic_needs_mapping_then_accepts_it(env):
    client, *_ = env
    body = upload(client, "/work-orders/preview", GENERIC).json()
    assert body["detected_format"] is None and body["needs_mapping"] and body["format"] == "generic"
    assert body["headers"][:2] == ["Ticket", "Opened"] and len(body["rows"]) == 3
    assert "downtime_hours" in body["fields"]
    body = upload(client, "/work-orders/preview", GENERIC, format="generic", column_map=GENERIC_MAP).json()
    assert not body["needs_mapping"] and body["valid_rows"] == 2 and body["rejected"][0]["row"] == 4


def test_preview_caps_rows_at_20(env):
    client, *_ = env
    csv = "WONUM,ASSETNUM,REPORTDATE\n" + "".join(f"W{i},P,2025-01-01\n" for i in range(30))
    body = upload(client, "/work-orders/preview", csv.encode()).json()
    assert len(body["rows"]) == 20 and body["total_rows"] == 30


@pytest.mark.parametrize("fields,status", [
    ({"format": "excel"}, 422), ({"column_map": "not json"}, 422), ({"column_map": "[1]"}, 422),
])
def test_bad_options(env, fields, status):
    client, *_ = env
    r = upload(client, "/work-orders/preview", MAXIMO, **fields)
    assert r.status_code == status


def test_wrong_extension_415(env):
    client, *_ = env
    assert upload(client, "/work-orders/import", MAXIMO, name="wo.xlsx").status_code == 415


def test_empty_file_is_coded_422(env):
    client, *_ = env
    r = upload(client, "/work-orders/import", b"")
    assert r.status_code == 422 and r.json()["error"]["code"] == "PARSER_WORKORDERS_INVALID"


# ---- import + lists ----------------------------------------------------------------------

def test_import_matches_lists_and_manual_match(env):
    client, who, db, repo = env
    press = seed_machine(db, "Press Line 1")
    seed_machine(db, "Packer 3")
    r = upload(client, "/work-orders/import", MAXIMO, name="maximo-2025.csv")
    assert r.status_code == 200, r.text
    imp = r.json()
    assert imp["format"] == "maximo" and imp["imported_rows"] == 4 and imp["rejected_rows"] == 4
    assert imp["matched_rows"] == 3 and imp["unmatched_rows"] == 1
    assert {x["row"] for x in imp["rejected"]} == {5, 6, 7, 8}
    assert client.get(f"/work-orders/imports/{imp['id']}").json()["id"] == imp["id"]

    hist = client.get(f"/machines/{press.id}/work-orders").json()
    assert {w["external_id"] for w in hist["items"]} == {"WO-1001", "WO-1002"}
    one = next(w for w in hist["items"] if w["external_id"] == "WO-1001")
    assert one["source_file"] == "maximo-2025.csv" and one["source_row"] == 2 and one["is_failure"]
    assert one["downtime_minutes"] == 180 and one["match_status"] == "matched"

    unmatched = client.get("/work-orders/unmatched").json()["items"]
    assert [w["external_id"] for w in unmatched] == ["WO-1007"]
    fixed = client.put(f"/work-orders/{unmatched[0]['id']}/match", json={"machine_id": str(press.id)})
    assert fixed.status_code == 200 and fixed.json()["match_status"] == "manual"
    assert client.get("/work-orders/unmatched").json()["items"] == []
    assert len(client.get(f"/machines/{press.id}/work-orders").json()["items"]) == 3


def test_manual_match_needs_a_target(env):
    client, *_ = env
    assert client.put(f"/work-orders/{uuid4()}/match", json={}).status_code == 422


def test_tenant_isolation(env):
    client, who, db, repo = env
    press = seed_machine(db, "Press Line 1")
    imp = upload(client, "/work-orders/import", MAXIMO).json()
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.get(f"/machines/{press.id}/work-orders").status_code == 404
    assert client.get(f"/work-orders/imports/{imp['id']}").status_code == 404
    assert client.get("/work-orders/unmatched").json()["items"] == []
    wid = repo.orders[0].id
    assert client.put(f"/work-orders/{wid}/match", json={"machine_id": str(press.id)}).status_code == 404


@pytest.mark.parametrize("method,path,scope", [
    ("post", "/work-orders/import", "ingest:write"),
    ("post", "/work-orders/preview", "ingest:write"),
    ("get", "/work-orders/unmatched", "plant:read"),
    ("get", f"/machines/{uuid4()}/work-orders", "plant:read"),
    ("get", f"/devices/{uuid4()}/work-orders", "plant:read"),
    ("get", f"/work-orders/imports/{uuid4()}", "plant:read"),
    ("put", f"/work-orders/{uuid4()}/match", "plant:write"),
])
def test_scopes(method, path, scope):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.auth import get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(wo_routes.router)
    others = frozenset({"plant:read", "plant:write", "ingest:write"}) - {scope}
    class Stub:
        def require(self, need):
            async def dep(request):
                from fastapi import HTTPException
                p = principal(scopes=others)
                if not p.has_scope(need):
                    raise HTTPException(403, "Not allowed to perform this action")
                yield p
            return dep

    app.dependency_overrides[get_authenticator] = lambda: Stub()
    c = TestClient(app, raise_server_exceptions=False)
    kw = {"files": {"file": ("a.csv", MAXIMO, "text/csv")}} if method == "post" else {}
    if method == "put":
        kw = {"json": {"machine_id": str(uuid4())}}
    r = getattr(c, method)(path, **kw)
    assert r.status_code == 403, (path, r.status_code, r.text)


# ---- large files go to a job --------------------------------------------------------------

def test_large_upload_becomes_a_job(env, monkeypatch, tmp_path):
    import jobqueue.client as jq
    from jobqueue import set_dispatcher
    from jobqueue.documents import LocalDocumentStore
    from jobqueue.status import MemoryJobStore, set_store

    client, *_ = env
    sent = []
    docs = LocalDocumentStore(tmp_path)
    monkeypatch.setattr(jq, "KINDS", (*jq.KINDS, wo_routes.JOB_KIND))  # registered by the lead (KINDS)
    monkeypatch.setattr("api.routes.jobs.get_documents", lambda: docs)
    monkeypatch.setattr(wo_routes, "SYNC_MAX_BYTES", 100)
    set_store(MemoryJobStore())
    set_dispatcher(lambda kind, kw: sent.append((kind, kw)))
    try:
        r = upload(client, "/work-orders/import", MAXIMO, name="big.csv", format="maximo",
                   column_map={"asset_ref": "LOCATION"})
    finally:
        set_dispatcher(None)
        set_store(None)
    assert r.status_code == 202, r.text
    assert r.json()["state"] == "queued"
    kind, kw = sent[0]
    assert kind == "import_work_orders" and kw["format"] == "maximo"
    assert kw["column_map"] == {"asset_ref": "LOCATION"} and kw["filename"] == "big.csv"
    assert docs.get(kw["document_ref"], kw["tenant_id"]) == MAXIMO

