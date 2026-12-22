"""Asset register routes (brief 64) on the in-memory store: preview, import, AI proposals, accept, scopes, jobs.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app.
DB-backed behaviour is covered in test_assets_db.py (real Postgres, RLS, llm_call_log).
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from uuid import uuid4

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.deps import get_llm_dep
from api.routes import assets as asset_routes

from assets_fake import install_fake_assets
from v3_harness import ALL_SCOPES, TENANT_B, USER_B, install_fake_store, make_client, principal

FIX = Path(__file__).resolve().parents[3] / "packages" / "parser" / "tests" / "fixtures"
MAXIMO = (FIX / "assets_maximo.csv").read_bytes()
GENERIC = (FIX / "assets_generic.csv").read_bytes()
GENERIC_MAP = {"external_id": "Tag", "description": "What", "manufacturer": "Brand", "model": "Type",
               "location": "Area", "criticality": "Crit"}


AI_SCOPES = ALL_SCOPES | {"ai:use"}      # sending rows to the model needs ai:use (brief 321)


def ai_reply(*items, model="fake-1") -> LLMResponse:
    return LLMResponse(text=json.dumps({"items": list(items)}), usage=Usage(120, 40), model=model)


CMP2 = {"key": "CMP-002", "manufacturer": "ATLAS COPCO", "model": "GA37", "category": "compressor",
        "confidence": 0.82, "notes": "GA is the Atlas Copco screw compressor series"}


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    repo, calls = install_fake_assets(monkeypatch, db)
    client, who = make_client(asset_routes.router)
    who.current = principal(scopes=AI_SCOPES)
    return client, who, repo, calls


def with_llm(client, *responses):
    llm = FakeLLM(list(responses))
    client.app.dependency_overrides[get_llm_dep] = lambda: llm
    return llm


def upload(client, path, data, name="assets.csv", **fields):
    form = {k: (json.dumps(v) if isinstance(v, dict) else str(v)) for k, v in fields.items()}
    return client.post(path, files={"file": (name, data, "text/csv")}, data=form)


# ---- preview -----------------------------------------------------------------------------

def test_preview_detects_format_and_plans(env):
    client, *_ = env
    r = upload(client, "/assets/preview", MAXIMO)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["detected_format"] == b["format"] == "maximo" and not b["needs_mapping"]
    assert b["rows"][0]["row_number"] == 2 and b["rows"][0]["ASSETNUM"] == "CMP-001"
    assert (b["total_rows"], b["valid_rows"]) == (8, 5) and {x["row"] for x in b["rejected"]} == {7, 8, 9}
    assert (b["clean_rows"], b["needs_review_rows"]) == (4, 1)
    assert b["lines"] == ["BODY-L1", "QC-LAB", "UTIL-AIR"] and b["categories"]["robot_cell"] == 2
    p0 = b["planned"][0]
    assert p0["manufacturer"] == "Atlas Copco" and p0["category"] == "compressor" and p0["clean"]
    assert "compressor" in p0["category_reason"]
    assert {f["name"] for f in b["formats"]} == {"maximo", "sap_pm", "fiix", "generic"}


def test_preview_generic_suggests_mapping_then_accepts_it(env):
    client, *_ = env
    b = upload(client, "/assets/preview", GENERIC).json()
    assert b["needs_mapping"] and b["detected_format"] is None and b["format"] == "generic"
    assert b["column_map"]["external_id"] == "Tag" and b["column_map"]["manufacturer"] == "Brand"
    assert len(b["rows"]) == 3 and "install_year" in b["fields"]
    b = upload(client, "/assets/preview", GENERIC, format="generic", column_map=GENERIC_MAP).json()
    assert not b["needs_mapping"] and b["valid_rows"] == 2 and b["rejected"][0]["row"] == 4


def test_preview_caps_rows_at_20(env):
    client, *_ = env
    csv = "ASSETNUM,DESCRIPTION,MANUFACTURER\n" + "".join(f"A{i},Pump {i},Grundfos\n" for i in range(30))
    b = upload(client, "/assets/preview", csv.encode()).json()
    assert len(b["rows"]) == 20 and len(b["planned"]) == 20 and b["total_rows"] == 30


def test_preview_xlsx(env):
    openpyxl = pytest.importorskip("openpyxl")
    client, *_ = env
    wb = openpyxl.Workbook()
    wb.active.append(["ASSETNUM", "DESCRIPTION", "MANUFACTURER", "MODELNUM"])
    wb.active.append(["X-1", "Chiller 1", "Trane", "CGAM 052"])
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post("/assets/preview", files={"file": ("reg.xlsx", buf.getvalue(), "application/octet-stream")})
    assert r.status_code == 200, r.text
    assert r.json()["planned"][0]["category"] == "hvac_chiller"


@pytest.mark.parametrize("name,fields,status", [
    ("a.csv", {"format": "excel"}, 422), ("a.csv", {"column_map": "not json"}, 422),
    ("a.csv", {"column_map": "[1]"}, 422), ("a.pdf", {}, 415), ("a.csv", {"plant_id": "nope"}, 422),
])
def test_bad_options(env, name, fields, status):
    client, *_ = env
    assert upload(client, "/assets/import", MAXIMO, name=name, **fields).status_code == status


def test_unparseable_file_is_422_with_code(env):
    client, *_ = env
    r = upload(client, "/assets/import", GENERIC)
    assert r.status_code == 422 and r.json()["error"]["code"] == "PARSER_ASSETS_INVALID"
    r = upload(client, "/assets/preview", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64, name="old.xlsx")
    assert r.status_code == 422 and "xlsx" in r.json()["error"]["message"]


# ---- import + AI -------------------------------------------------------------------------

def test_import_maps_machines_and_queues_ai_proposals(env):
    client, _, repo, calls = env
    llm = with_llm(client, ai_reply(CMP2))
    r = upload(client, "/assets/import", MAXIMO)
    assert r.status_code == 200, r.text
    imp = r.json()
    assert (imp["imported_rows"], imp["rejected_rows"], imp["machines_created"]) == (5, 3, 5)
    assert (imp["clean_rows"], imp["needs_review_rows"], imp["proposals"]) == (4, 1, 1)
    assert imp["ai_status"] == "done" and imp["lines_created"] == 3
    # only the messy row was sent, and the call was logged (usage only)
    assert len(llm.calls) == 1 and "ATLAS GA37 COMP #2" in llm.calls[0]["messages"][0].text
    assert "Air compressor 1" not in llm.calls[0]["messages"][0].text
    assert calls.rows == [dict(tenant_id=calls.rows[0]["tenant_id"], feature="asset_normalize", model="fake-1",
                               input_tokens=120, output_tokens=40, latency_ms=calls.rows[0]["latency_ms"],
                               cost_usd=calls.rows[0]["cost_usd"])]

    # nothing applied yet: the machine is still unmatched, the proposal waits for a person
    um = client.get("/assets/unmatched").json()["items"]
    assert [m["external_id"] for m in um] == ["CMP-002"] and um[0]["manufacturer"] is None
    props = client.get("/assets/proposals", params={"import_id": imp["id"]}).json()["items"]
    assert len(props) == 1
    p = props[0]
    assert p["source_kind"] == "asset_register" and p["target_table"] == "machine" and p["status"] == "proposed"
    assert p["payload"]["manufacturer"] == "Atlas Copco" and p["payload"]["category"] == "compressor"
    assert p["evidence"][0]["excerpt"].startswith("description: ATLAS GA37 COMP #2")
    assert p["evidence"][0]["locator"]["row"] == 3 and p["confidence"] == pytest.approx(0.82)
    assert client.get("/assets/proposals", params={"max_confidence": 0.5}).json()["items"] == []

    # a person accepts (with a correction)
    acc = client.post(f"/assets/proposals/{p['id']}/accept", json={"model": "GA37 VSD"})
    assert acc.status_code == 200, acc.text
    a = acc.json()
    assert (a["machine"]["manufacturer"], a["machine"]["model"], a["machine"]["category"]) == \
        ("Atlas Copco", "GA37 VSD", "compressor")
    assert a["proposal"]["status"] == "confirmed" and a["proposal"]["target_id"] == a["machine"]["id"]
    assert client.get("/assets/unmatched").json()["items"] == []
    assert client.post(f"/assets/proposals/{p['id']}/accept").status_code == 409

    ms = client.get(f"/assets/imports/{imp['id']}/machines", params={"limit": 2}).json()
    assert len(ms["items"]) == 2 and ms["next_cursor"]
    got = client.get(f"/assets/imports/{imp['id']}").json()
    assert got["proposals"] == 1 and got["filename"] == "assets.csv"


def test_import_without_ai_configured_keeps_rows_unmatched(env):
    client, *_ = env
    imp = upload(client, "/assets/import", MAXIMO).json()   # get_llm_dep -> 503 -> None
    assert imp["ai_status"] == "not_configured" and imp["proposals"] == 0
    assert [m["external_id"] for m in client.get("/assets/unmatched").json()["items"]] == ["CMP-002"]
    # once configured, normalise the same import
    with_llm(client, ai_reply(CMP2))
    again = client.post(f"/assets/imports/{imp['id']}/normalize").json()
    assert again["ai_status"] == "done" and again["proposals"] == 1
    # nothing left to propose: no further model call
    llm = with_llm(client)
    assert client.post(f"/assets/imports/{imp['id']}/normalize").json()["proposals"] == 1 and not llm.calls


def test_import_with_normalize_off_makes_no_ai_call(env):
    client, *_ = env
    llm = with_llm(client)
    imp = upload(client, "/assets/import", MAXIMO, normalize="false").json()
    assert imp["ai_status"] == "skipped" and not llm.calls


def test_invalid_ai_reply_twice_marks_failed_but_import_stands(env):
    client, _, _, calls = env
    bad = LLMResponse(text="nope", usage=Usage(5, 5), model="fake-1")
    with_llm(client, bad, bad)
    imp = upload(client, "/assets/import", MAXIMO).json()
    assert imp["ai_status"] == "failed" and imp["machines_created"] == 5 and imp["proposals"] == 0
    assert calls.rows[0]["input_tokens"] == 10


def test_provider_outage_degrades(env):
    client, *_ = env

    class Down:
        def complete(self, *a, **k):
            raise RuntimeError("provider down")

    client.app.dependency_overrides[get_llm_dep] = lambda: Down()
    imp = upload(client, "/assets/import", MAXIMO)
    assert imp.status_code == 200 and imp.json()["ai_status"] == "failed"


def test_ai_never_applies_without_a_person(env):
    client, *_ = env
    with_llm(client, ai_reply(dict(CMP2, confidence=0.99)))
    upload(client, "/assets/import", MAXIMO)
    m = client.get("/assets/unmatched").json()["items"][0]
    assert m["manufacturer"] is None and m["category"] == "other"


def test_reimport_updates_instead_of_duplicating(env):
    client, *_ = env
    first = upload(client, "/assets/import", MAXIMO, normalize="false").json()
    again = upload(client, "/assets/import", MAXIMO, normalize="false",
                   plant_id=first["plant_id"]).json()
    assert (again["machines_created"], again["machines_updated"]) == (0, 5)


# ---- scopes, tenants, jobs ---------------------------------------------------------------

@pytest.mark.parametrize("method,path,scope", [
    ("post", "/assets/preview", "ingest:write"), ("post", "/assets/import", "ingest:write"),
    ("get", "/assets/unmatched", "plant:read"), ("get", "/assets/proposals", "plant:read"),
    ("post", f"/assets/proposals/{uuid4()}/accept", "plant:write"),
    ("post", f"/assets/imports/{uuid4()}/normalize", "ingest:write"),
    ("get", f"/assets/imports/{uuid4()}", "plant:read"),
])
def test_scopes(method, path, scope):
    """Each route needs exactly its scope: a caller with every other scope gets 403."""
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient

    from api.core.auth import get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(asset_routes.router)
    others = frozenset({"plant:read", "plant:write", "ingest:write"}) - {scope}

    class Stub:
        def require(self, need):
            async def dep(request):
                p = principal(scopes=others)
                if not p.has_scope(need):
                    raise HTTPException(403, "Not allowed to perform this action")
                yield p
            return dep

    app.dependency_overrides[get_authenticator] = lambda: Stub()
    c = TestClient(app, raise_server_exceptions=False)
    kw = {"files": {"file": ("a.csv", MAXIMO, "text/csv")}} if path in ("/assets/preview", "/assets/import") else {}
    r = getattr(c, method)(path, **kw)
    assert r.status_code == 403, (path, r.status_code, r.text)


def test_other_tenant_sees_nothing(env):
    client, who, *_ = env
    with_llm(client, ai_reply(CMP2))
    imp = upload(client, "/assets/import", MAXIMO).json()
    pid = client.get("/assets/proposals").json()["items"][0]["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=AI_SCOPES)
    assert client.get(f"/assets/imports/{imp['id']}").status_code == 404
    assert client.get("/assets/unmatched").json()["items"] == []
    assert client.get("/assets/proposals").json()["items"] == []
    assert client.post(f"/assets/proposals/{pid}/accept").status_code == 404


def test_accept_rejects_unknown_category(env):
    client, *_ = env
    with_llm(client, ai_reply(CMP2))
    upload(client, "/assets/import", MAXIMO)
    pid = client.get("/assets/proposals").json()["items"][0]["id"]
    assert client.post(f"/assets/proposals/{pid}/accept", json={"category": "spaceship"}).status_code == 422


def test_large_file_goes_to_a_job(env, monkeypatch):
    client, *_ = env
    from jobqueue import client as jq
    from jobqueue.status import MemoryJobStore, set_store

    sent = {}
    monkeypatch.setattr(jq, "KINDS", (*jq.KINDS, "import_assets"))   # until the lead registers the kind
    monkeypatch.setattr(asset_routes, "_store_document", lambda data, name, tenant: "doc-1")

    async def fake_accept(kind, params, idem, tenant):
        sent.update(kind=kind, params=params, idem=idem)
        return asset_routes.JobAccepted(job_id="job-1", state="queued")

    monkeypatch.setattr(asset_routes, "_accept", fake_accept)
    set_store(MemoryJobStore())
    big = MAXIMO + b"".join(f"Z{i},Pump {i},Grundfos,CR,S{i},L,,3,2015,Pump,X\n".encode() for i in range(30_000))
    assert len(big) > asset_routes.SYNC_MAX_BYTES
    r = client.post("/assets/import", files={"file": ("big.csv", big, "text/csv")}, data={"format": "maximo"},
                    headers={"Idempotency-Key": "k-1"})
    assert r.status_code == 202 and r.json()["job_id"] == "job-1"
    assert sent["kind"] == "import_assets" and sent["params"]["document_ref"] == "doc-1"
    assert sent["params"]["format"] == "maximo" and sent["params"]["filename"] == "big.csv"
    set_store(None)
