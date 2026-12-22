"""Asset register routes on a real Postgres (migrations 0001-0016, RLS): store.assets, review queue, llm_call_log.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise.
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "packages" / "parser" / "tests" / "fixtures"
MAXIMO = (FIX / "assets_maximo.csv").read_bytes()
SAP = (FIX / "assets_sap_ie05.csv").read_bytes()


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
        if raw.execute("select to_regclass('public.asset_import')").fetchone()[0] is None:
            raw.execute((REPO / "db" / "migrations" / "0016_asset_register.sql").read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Asset Tenant A", "Asset Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import ALL_SCOPES, make_client, principal

    from api.routes import assets as asset_routes
    from api.routes import review

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(asset_routes.router, review.router)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1],
                            scopes=ALL_SCOPES | {"review:read", "review:write", "ai:use"})
    return c, who


def ai(c, *items):
    from api.deps import get_llm_dep

    llm = FakeLLM([LLMResponse(text=json.dumps({"items": list(items)}), usage=Usage(300, 80), model="fake-1")])
    c.app.dependency_overrides[get_llm_dep] = lambda: llm
    return llm


def test_import_ai_review_accept_reject_rls_and_call_log(client, tenants, engine):
    c, who = client
    ai(c, {"key": "CMP-002", "manufacturer": "Atlas Copco", "model": "GA37", "category": "compressor",
           "confidence": 0.8})
    r = c.post("/assets/import", files={"file": ("maximo.csv", MAXIMO, "text/csv")})
    assert r.status_code == 200, r.text
    imp = r.json()
    assert (imp["machines_created"], imp["needs_review_rows"], imp["proposals"], imp["ai_status"]) == (5, 1, 1, "done")

    with engine.begin() as conn:
        logs = conn.execute(text("select feature, model, input_tokens, output_tokens from llm_call_log "
                                 "where tenant_id = :t"), {"t": tenants[0][0]}).all()
    assert [tuple(x) for x in logs] == [("asset_normalize", "fake-1", 300, 80)]

    # the proposal is in the shared review queue, with its evidence
    pending = c.get("/review/pending").json()["items"]
    item = next(x for x in pending if x["source_kind"] == "asset_register")
    assert item["payload"]["external_id"] == "CMP-002" and item["evidence"][0]["kind"] == "text_span"
    acc = c.post(f"/assets/proposals/{item['id']}/accept").json()
    assert acc["machine"]["manufacturer"] == "Atlas Copco" and acc["proposal"]["status"] == "confirmed"
    assert acc["proposal"]["reviewed_by"] == tenants[0][1]
    assert c.get("/assets/unmatched").json()["items"] == []

    # SAP file into the same plant: a proposal a person rejects is not proposed again
    ai(c, {"key": "10004713", "manufacturer": "ENGEL", "model": None, "category": "hvac_chiller",
           "confidence": 0.5})
    sap = c.post("/assets/import", files={"file": ("ie05.csv", SAP, "text/csv")},
                 data={"plant_id": imp["plant_id"]}).json()
    assert sap["proposals"] == 1 and sap["rejected_rows"] == 1
    pid = c.get("/assets/proposals", params={"import_id": sap["id"]}).json()["items"][0]["id"]
    rej = c.post(f"/review/{pid}/reject", json={"reason": "it is a temperature control unit"})
    assert rej.status_code == 200 and rej.json()["status"] == "rejected"
    llm = ai(c)
    assert c.post(f"/assets/imports/{sap['id']}/normalize").json()["proposals"] == 1 and not llm.calls
    ms = c.get(f"/assets/imports/{sap['id']}/machines").json()["items"]
    tcu = next(m for m in ms if m["external_id"] == "10004713")
    sgm = next(m for m in ms if m["external_id"] == "10004712")
    assert tcu["parent_machine_id"] == sgm["id"] and tcu["line_name"] == "DE01-H2-MOLD"
    assert sgm["manufacturer"] == "ENGEL" and sgm["category"] == "injection_molding"

    # RLS: tenant B sees nothing
    from v3_harness import principal
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1])
    assert c.get(f"/assets/imports/{imp['id']}").status_code == 404
    assert c.get("/assets/unmatched").json()["items"] == []
    assert c.get("/assets/proposals").json()["items"] == []
    assert c.post(f"/assets/proposals/{pid}/accept").status_code == 404
