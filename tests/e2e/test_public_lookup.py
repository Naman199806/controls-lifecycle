"""E2E (brief 80): the free public part lookup over the real store, no login.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise):
1. A tenant's AI lifecycle proposal for a part is pending: the public lookup is a miss (proposals never show).
2. A person confirms it: the same catalog writes the review confirm makes (lifecycle record + successor
   link, each with its source). Now the public lookup returns status, dates, last checked, the cited source
   and the successor with a rule verdict from the rules engine (a rule file written for this test).
3. The tenant's evidence excerpt never appears in the public answer; a second tenant-only proposal stays a miss.
4. Bad input is refused before the database, and the per-IP limiter answers 429 with Retry-After.

Synthetic data only; no LLM, no network.
"""
from __future__ import annotations

import logging
import os
import sys
import uuid
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_equipment_risk import GRANTS, SUPABASE_SHIM, _psycopg  # noqa: E402

SRC = "https://vendor.example.com/lifecycle/ple-bridge"
LINK_SRC = "https://vendor.example.com/migration/ple-bridge"
RULE_SRC = "https://vendor.example.com/rules/ple-bridge"
SECRET_EXCERPT = "Plant 7 line 3 bridge, tenant-only note"
RA = "Rockwell Automation"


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
    yield eng, _psycopg(url)
    eng.dispose()
    if container is not None:
        container.stop()


@pytest.fixture
def public(engine, monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from rules import load_rules

    from api.core import install
    from api.core.settings import Settings, get_settings
    from api.routes import public_lookup as route

    eng, url = engine
    tag = uuid.uuid4().hex[:6].upper()
    old, new, other = f"PLE-{tag}", f"PLE-{tag}N", f"PLE-{tag}X"
    rule_file = tmp_path / "ple.synthetic.yaml"
    rule_file.write_text(
        "schema_version: 1\ndata_version: e2e-80\nsynthetic: true\nrules:\n"
        f"  - id: ple-{tag.lower()}-successor\n    kind: successor_link\n    vendor: {RA}\n"
        f"    catalog: {old}\n    successor_catalog: {new}\n    source_url: {RULE_SRC}\n"
        "    source_note: \"SYNTHETIC. Vendor migration guide names the successor.\"\n", encoding="utf-8")

    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    app = FastAPI()
    install(app, Settings(APP_ENV="test", RATE_LIMIT_PER_MIN=0))
    app.include_router(route.router)
    limiter = route.PublicLookupLimiter(per_minute=6)
    app.dependency_overrides[route.get_limiter] = lambda: limiter
    app.dependency_overrides[route.get_rules_dep] = lambda: load_rules([rule_file], include_synthetic=True)
    yield type("P", (), {"client": TestClient(app, raise_server_exceptions=False), "engine": eng,
                         "old": old, "new": new, "other": other, "tag": tag})
    get_settings.cache_clear()


def _tenant(engine):
    from sqlalchemy import text
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Public lookup e2e') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return tid, uid


def _propose(engine, tid, uid, catalog_number):
    from store import EvidenceIn, extractions, tenant_session
    with tenant_session(engine, tid, uid) as s:
        return extractions.propose(
            s, source_kind="web_page", target_table="lifecycle_record", confidence=0.9, model="fake",
            payload={"manufacturer": RA, "catalog_number": catalog_number, "lifecycle_status": "discontinued",
                     "source_url": SRC},
            evidence=[EvidenceIn(kind="url", locator={"url": SRC}, excerpt=SECRET_EXCERPT)])


def test_public_lookup_shows_only_confirmed_catalog_facts(public, caplog):
    from store import catalog, extractions, service_session, tenant_session

    caplog.set_level(logging.INFO, logger="api.public_lookup")
    c = public.client
    tid, uid = _tenant(public.engine)
    x = _propose(public.engine, tid, uid, public.old)
    _propose(public.engine, tid, uid, public.other)

    # 1. pending proposal: nothing public yet
    r = c.get("/public/parts/lookup", params={"q": public.old.lower()})
    assert r.status_code == 200 and r.json()["found"] is False and r.json()["results"] == []

    # 2. a person confirms: the catalog writes review's confirm makes
    with service_session(public.engine) as s:
        rec = catalog.record_lifecycle(s, manufacturer=RA, catalog_number=public.old, status="discontinued",
                                       source_url=SRC, last_time_buy=date(2025, 3, 31))
        to = catalog.ensure_part(s, RA, public.new)
        catalog.record_lifecycle(s, manufacturer=RA, catalog_number=public.new, status="active",
                                 source_url=SRC + "/new")
        catalog.link_successor(s, from_part_id=rec.catalog_part_id, to_part_id=to, kind="needs_migration",
                               source_url=LINK_SRC)
        with tenant_session(public.engine, tid, uid) as ts:
            extractions.confirm(ts, x.id, uid, target_id=rec.id)

    r = c.get("/public/parts/lookup", params={"q": f" {public.old.lower()} "})
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "public, max-age=3600"
    j = r.json()
    assert j["found"] is True and j["catalog_number"] == public.old
    (p,) = j["results"]
    assert (p["manufacturer"], p["status"], p["status_label"]) == (RA, "discontinued", "Discontinued")
    assert p["last_time_buy"] == "2025-03-31" and date.fromisoformat(p["last_checked"])
    assert p["source"]["url"] == SRC
    (rep,) = p["replacements"]
    assert (rep["catalog_number"], rep["status"]) == (public.new, "active")
    assert rep["link"] == {"kind": "needs_migration", "source_url": LINK_SRC}
    v = rep["verdict"]
    assert v["label"] == "Rule verdict" and v["result"] == "needs_review"
    assert v["rule_ids"] == [f"ple-{public.tag.lower()}-successor"]
    assert v["citations"][0]["source_url"] == RULE_SRC and "migration guide" in v["citations"][0]["quote"]

    # 3. no tenant data in the public answer; the other proposal is still a miss
    assert SECRET_EXCERPT not in r.text and str(tid) not in r.text
    assert c.get("/public/parts/lookup", params={"q": public.other}).json()["found"] is False
    outcomes = [(rec.outcome, rec.catalog_number) for rec in caplog.records if rec.getMessage() == "public lookup"]
    assert outcomes == [("miss", public.old), ("hit", public.old), ("miss", public.other)]

    # 4. abuse limits
    bad = c.get("/public/parts/lookup", params={"q": "PLE-%"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "REQUEST_INVALID"
    codes = [c.get("/public/parts/lookup", params={"q": public.old}).status_code for _ in range(4)]
    assert codes[-1] == 429
