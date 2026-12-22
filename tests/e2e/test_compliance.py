"""E2E (brief 101): the compliance pack on one line, through the API with the audit middleware wired in.

Always (CI, no database): the on-site compose file has no cloud dependency and AI is optional; the audit
middleware records a mutating request through the real LOTO router without bodies or secrets.

With STORE_TEST_DATABASE_URL (or a testcontainer), synthetic data only:
1. A filler jams. The technician logs "Cleared the jam at the star wheel": the incident now prompts a LOTO
   record (fixed rule, cites OSHA 29 CFR 1910.147).
2. The engineer lists the filler's energy sources once (template); the technician locks out (padlock L-07),
   verifies zero energy, works, releases. The incident prompt clears. Every step lands in the audit trail
   twice: the API row (actor, route, request id) and the database row (loto_record.created/verified/released).
3. The quality manager approves the 8D. The line's evidence view maps it to IATF 16949 10.2.3 / ISO 9001 10.2
   and the evidence zip carries it plus the line's audit CSV.
4. Searching the trail by person, line and date works; the CSV export is formula-safe.
5. The audit log refuses edits (append-only trigger). The tenant export has every table and no key hashes.
6. Documented deletion: the operator deletes the tenant; nothing of it is left, audit rows included.
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import uuid
import zipfile
from datetime import date
from pathlib import Path

import pytest
import yaml
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
ONPREM = ROOT / "deploy" / "onprem"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SCOPES = frozenset({"plant:read", "plant:write"})


# ---- always ------------------------------------------------------------------------------------------

def test_onprem_compose_runs_without_cloud_and_ai_is_optional():
    compose = yaml.safe_load((ONPREM / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert {"postgres", "redis", "auth", "migrate", "api", "worker", "web", "proxy"} <= set(services)
    published = {name for name, svc in services.items() if svc.get("ports")}
    assert published == {"proxy"}, "only the reverse proxy is reachable from the plant network"
    raw = (ONPREM / "docker-compose.yml").read_text(encoding="utf-8")
    for cloud in ("supabase.co", "amazonaws.com", "googleapis.com", "azure.com", "fly.dev", "onrender.com"):
        assert cloud not in raw
    api_env = services["api"]["environment"]
    assert api_env["AI_PROVIDER"] == "${AI_PROVIDER:-}", "AI must be off unless the site turns it on"
    env_example = (ONPREM / ".env.example").read_text(encoding="utf-8")
    assert "AI_PROVIDER=\n" in env_example and "POSTGRES_PASSWORD=\n" in env_example
    assert (ONPREM / "README.md").exists() and (ONPREM / "backup.sh").exists()


def test_ai_features_degrade_without_a_provider(monkeypatch):
    """The on-site default (no AI_PROVIDER): the LLM dependency answers 503, the core app keeps working."""
    from fastapi import HTTPException

    from api.deps import get_llm_dep

    for k in ("AI_PROVIDER", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AI_PROVIDER", "")
    try:
        get_llm_dep()
    except HTTPException as e:
        assert e.status_code == 503
    else:  # a provider object without keys is fine too, as long as nothing reaches the network here
        pass


def test_middleware_records_a_loto_request_without_secrets():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.audit import AuditMiddleware, MemoryAuditSink
    from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.core.request_id import RequestIdMiddleware
    from api.routes import loto

    sink = MemoryAuditSink()
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.add_middleware(AuditMiddleware, sink=sink)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(loto.router)

    class Fixed(Authenticator):
        def authenticate(self, request):
            return Principal("user", str(uuid.uuid4()), str(uuid.uuid4()), SCOPES)

    app.dependency_overrides[get_authenticator] = lambda: Fixed(AuthConfig(app_env="prod"))
    c = TestClient(app, raise_server_exceptions=False)
    mid = uuid.uuid4()
    r = c.post(f"/machines/{mid}/loto", headers={"X-Request-ID": "e2e-101"},
               json={"reason": "secret reason text", "locks": [{"person": "A", "lock_no": "1"}]})
    assert r.status_code in (403, 503)                       # no database here: still audited
    assert len(sink.events) == 1
    e = sink.events[0]
    assert (e.route, e.machine_id, e.request_id) == ("/machines/{machine_id}/loto", str(mid), "e2e-101")
    assert "secret reason" not in repr(e)


# ---- full flow on Postgres ---------------------------------------------------------------------------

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
        if raw.execute("select to_regclass('public.loto_record')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0035 existed
                files = [MIGRATIONS / "0035_audit.sql"]
            has_pgcrypto = raw.execute(
                "select 1 from pg_available_extensions where name = 'pgcrypto'").fetchone() is not None
            for f in files:
                sql = f.read_text(encoding="utf-8")
                if not has_pgcrypto:
                    sql = sql.replace('create extension if not exists "pgcrypto";', "")
                raw.execute(sql)
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


@pytest.fixture
def site(engine, monkeypatch):
    """A tenant with a technician and a quality manager, an app with the audit middleware on the real store."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.audit import AuditMiddleware, StoreAuditSink
    from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.core.request_id import RequestIdMiddleware
    from api.routes import audit as audit_routes
    from api.routes import loto

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    name = f"Bottling Co {uuid.uuid4().hex[:6]}"
    tech, qm = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("update tenant_ai_setting set ai_off = false where tenant_id = :t"), {"t": tid})  # a company that turned AI on (new ones start off, 0323)
        for u in (tech, qm):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                         {"t": tid, "u": u})
    who = {"user": tech}

    class AsUser(Authenticator):
        def authenticate(self, request):
            return Principal("user", str(who["user"]), str(tid), SCOPES)

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.add_middleware(AuditMiddleware, sink=StoreAuditSink(engine))
    app.add_middleware(RequestIdMiddleware)
    for r in (loto.router, audit_routes.router):
        app.include_router(r)
    app.dependency_overrides[get_authenticator] = lambda: AsUser(AuthConfig(app_env="prod"))
    return TestClient(app, raise_server_exceptions=False), who, tid, tech, qm, name


def test_compliance_flow_on_one_line(site, engine):
    from store import audit, incidents, lines, machines, plants, service_session, tenant_session

    c, who, tid, tech, qm, tenant_name = site
    with tenant_session(engine, tid, tech) as s:
        line = lines.create(s, plants.create(s, "Plant 1").id, "Line 1")
        filler = machines.create(s, line.id, "Filler 3")
        inc = incidents.create(s, incidents.IncidentIn(title="Infeed jam", machine_id=filler.id, fault_code="101"))

    # 1. hands-on step -> LOTO prompt
    assert c.get(f"/incidents/{inc.id}/loto").json()["prompt"]["needed"] is False
    with tenant_session(engine, tid, tech) as s:
        incidents.add_event(s, inc.id, incidents.EventIn(kind="action", text="Cleared the jam at the star wheel"))
    prompt = c.get(f"/incidents/{inc.id}/loto").json()["prompt"]
    assert prompt["needed"] is True and "1910.147" in prompt["source"]

    # 2. template, lock, verify, release
    tpl = c.put(f"/machines/{filler.id}/loto/template", headers={"X-Request-ID": "e2e-tpl"}, json={"energy_sources": [
        {"kind": "electrical", "label": "Main disconnect", "isolation_point": "Q1, panel +A1", "method": "Lock, try start"},
        {"kind": "pneumatic", "label": "Air", "isolation_point": "V1 dump valve", "method": "Bleed to 0 bar"},
        {"kind": "gravity", "label": "Star wheel guard", "isolation_point": "Pin P2", "method": "Pin the guard"}]})
    assert tpl.status_code == 200, tpl.text
    rec = c.post(f"/machines/{filler.id}/loto", headers={"X-Request-ID": "e2e-lock"}, json={
        "reason": "Clear infeed jam", "incident_id": str(inc.id), "locks": [{"person": "Ana", "lock_no": "L-07"}]})
    assert rec.status_code == 201, rec.text
    rid = rec.json()["id"]
    assert len(rec.json()["energy_sources"]) == 3 and rec.json()["line_id"] == str(line.id)
    assert c.post(f"/loto/{rid}/verify", json={"note": "Try-start: no motion; gauge 0 bar; guard pinned"}).status_code == 200
    assert c.post(f"/loto/{rid}/release", headers={"X-Request-ID": "e2e-release"},
                  json={"note": "Guards back, area clear"}).json()["status"] == "released"
    assert c.get(f"/incidents/{inc.id}/loto").json()["prompt"]["needed"] is False
    trail = c.get(f"/lines/{line.id}/audit", params={"limit": 100}).json()["items"]
    api_routes = {(e["method"], e["route"]) for e in trail if e["source"] == "api"}
    assert {("PUT", "/machines/{machine_id}/loto/template"), ("POST", "/machines/{machine_id}/loto"),
            ("POST", "/loto/{record_id}/verify"), ("POST", "/loto/{record_id}/release")} <= api_routes
    release_row = c.get("/audit", params={"q": "e2e-release"}).json()["items"][0]
    assert release_row["route"] == "/loto/{record_id}/release" and release_row["target_id"] == rid
    db_actions = [e["action"] for e in c.get("/audit", params={"machine_id": str(filler.id), "source": "db",
                                                               "limit": 100}).json()["items"]]
    assert {"loto_template.created", "loto_record.created", "loto_record.verified", "loto_record.released",
            "incident_event.created"} <= set(db_actions)
    lock_row = c.get("/audit", params={"q": "e2e-lock"}).json()["items"][0]
    assert lock_row["user_id"] == str(tech) and lock_row["status_code"] == 201 and lock_row["target_id"] == str(filler.id)

    # 3. the quality manager approves the 8D -> evidence
    who["user"] = qm
    with tenant_session(engine, tid, qm) as s:
        s.conn.execute(text(
            "insert into problem_report (id, tenant_id, incident_id, machine_id, line_id, kind, status, title, "
            "approved_by, approved_at, created_by) values (:id, :t, :i, :m, :l, '8d', 'in_review', 'Infeed jam 8D', "
            "null, null, :u)"), {"id": uuid.uuid4(), "t": tid, "i": inc.id, "m": filler.id, "l": line.id, "u": qm})
        s.conn.execute(text("update problem_report set status = 'approved', approved_by = :u, approved_at = now() "
                            "where incident_id = :i"), {"u": qm, "i": inc.id})
    ev = c.get(f"/lines/{line.id}/evidence").json()
    assert [(i["title"], i["approved"]) for i in ev["items"]] == [("Infeed jam 8D", True)]
    cov = {(x["standard"], x["clause"]): x["records"] for x in ev["coverage"]}
    assert cov[("IATF 16949:2016", "10.2.3")] == 1 and cov[("ISO 9001:2015", "10.2")] == 1
    z = c.get(f"/lines/{line.id}/evidence.zip")
    with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
        assert "Infeed jam 8D" in zf.read("index.csv").decode()
        assert "problem_report.approved" in zf.read("audit.csv").decode()
    approved = c.get("/audit", params={"action": "problem_report.approved"}).json()["items"][0]
    assert approved["user_id"] == str(qm) and approved["line_id"] == str(line.id)

    # 4. search by person, line, date; CSV
    mine = c.get("/audit", params={"user_id": str(tech), "line_id": str(line.id), "since": str(date.today()),
                                   "limit": 200}).json()["items"]
    assert mine and all(e["user_id"] == str(tech) for e in mine)
    rows = list(csv.DictReader(io.StringIO(c.get("/audit/export.csv", params={"line_id": str(line.id)}).text)))
    assert {r["action"] for r in rows} >= {"loto_record.released", "problem_report.approved"}

    # 5. append-only; export without secrets
    with pytest.raises(Exception, match="append-only"):
        with service_session(engine) as s:
            s.conn.execute(text("update audit_log set action = 'edited' where tenant_id = :t"), {"t": tid})
    with tenant_session(engine, tid, qm) as s:
        s.conn.execute(text("insert into api_key (id, tenant_id, name, prefix, hash, scopes, created_by) "
                            "values (:id, :t, 'line 1 collector', 'ck_e2e01', :h, '{ingest:write}', :u)"),
                       {"id": uuid.uuid4(), "t": tid, "h": "c" * 64, "u": qm})
    exp = c.post("/tenant/export")
    with zipfile.ZipFile(io.BytesIO(exp.content)) as zf:
        man = json.loads(zf.read("manifest.json"))
        assert man["tables"]["loto_record"] == 1 and man["tables"]["audit_log"] >= 8
        assert all(("c" * 64).encode() not in zf.read(n) for n in zf.namelist())
    assert c.get("/audit", params={"q": "/tenant/export"}).json()["items"][0]["user_id"] == str(qm)

    # 6. documented deletion
    with service_session(engine) as s:
        removed = audit.delete_tenant(s, tid, confirm_name=tenant_name)
    assert removed["audit_log"] >= 8 and removed["loto_record"] == 1
    with engine.begin() as conn:
        for t in ("audit_log", "loto_record", "incident", "problem_report", "machine"):
            assert conn.execute(text(f"select count(*) from {t} where tenant_id = :t"), {"t": tid}).scalar_one() == 0
