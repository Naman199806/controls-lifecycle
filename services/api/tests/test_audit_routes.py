"""Audit, retention, evidence and export routes (brief 101), on a real Postgres with RLS (skipped otherwise).

Also runs the audit middleware against the real store: a mutating request lands in audit_log with the
actor, route, target and request id, next to the row the database trigger wrote for the same change."""
from __future__ import annotations

import csv
import io
import json
import uuid
import zipfile
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from api.routes import audit as audit_routes
from api.routes import loto as loto_routes


@pytest.fixture(scope="module")
def engine():
    from compliance_harness import migrated_engine

    eng = migrated_engine()
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    from compliance_harness import make_tenants

    return make_tenants(engine, ("Audit routes A", "Audit routes B"))


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(audit_routes.router, loto_routes.router)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1], scopes=frozenset({"plant:read", "plant:write"}))
    return c, who


def _record(engine, tenant, action, **kw):
    from store import audit, tenant_session

    with tenant_session(engine, *tenant) as s:
        return audit.record(s, action, **kw)


def test_search_filters_and_line_view(client, engine, tenants):
    from compliance_harness import line_machine

    c, _ = client
    line_id, machine_id = line_machine(engine, tenants[0])
    _record(engine, tenants[0], "POST /lines/{line_id}/loto", line_id=line_id, route="/lines/{line_id}/loto",
            method="POST", status_code=201, request_id="rq-line")
    _record(engine, tenants[0], "PUT /settings/compliance", route="/settings/compliance", method="PUT", status_code=200)
    page = c.get("/audit", params={"line_id": str(line_id)}).json()
    assert [e["request_id"] for e in page["items"]] == ["rq-line"]
    assert c.get(f"/lines/{line_id}/audit").json()["items"][0]["request_id"] == "rq-line"
    assert c.get("/audit", params={"q": "rq-line"}).json()["items"][0]["line_id"] == str(line_id)
    assert c.get("/audit", params={"user_id": tenants[0][1], "q": "settings"}).json()["items"][0]["method"] == "PUT"
    today = datetime.now(timezone.utc).date()  # the API stores UTC timestamps
    assert c.get("/audit", params={"since": str(today + timedelta(days=2))}).json()["items"] == []
    assert c.get("/audit", params={"until": str(today), "q": "rq-line"}).json()["items"] != []
    bad = c.get("/audit", params={"since": str(today), "until": str(today - timedelta(days=3))})
    assert bad.status_code == 422
    assert c.get("/audit", params={"cursor": "garbage"}).status_code == 400
    assert c.get(f"/lines/{uuid.uuid4()}/audit").status_code == 404


def test_csv_export(client, engine, tenants):
    c, _ = client
    _record(engine, tenants[0], "POST /x", route="=cmd()", method="POST", status_code=200, request_id="rq-csv")
    r = c.get("/audit/export.csv", params={"q": "rq-csv"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.headers["x-truncated"] == "false" and "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 1 and rows[0]["route"] == "'=cmd()" and rows[0]["request_id"] == "rq-csv"


def test_retention_settings(client):
    c, _ = client
    got = c.get("/settings/compliance").json()
    assert got["audit_retention_days"] == 2555 and got["min_retention_days"] == 365
    assert c.put("/settings/compliance", json={"audit_retention_days": 30}).status_code == 422
    put = c.put("/settings/compliance", json={"audit_retention_days": 3650})
    assert put.status_code == 200 and put.json()["audit_retention_days"] == 3650
    assert c.get("/settings/compliance").json()["loto_retention_days"] == 2555


def test_evidence_view_and_zip(client, engine, tenants):
    from compliance_harness import line_machine
    from store import incidents, tenant_session

    c, _ = client
    line_id, machine_id = line_machine(engine, tenants[0])
    with tenant_session(engine, *tenants[0]) as s:
        inc = incidents.create(s, incidents.IncidentIn(title="Jam", machine_id=machine_id))
        s.conn.execute(text(
            "insert into problem_report (id, tenant_id, incident_id, machine_id, line_id, kind, status, title, "
            "approved_by, approved_at, created_by) values (:id, :t, :i, :m, :l, '8d', 'approved', 'Jam 8D', :u, now(), :u)"),
            {"id": uuid.uuid4(), "t": s.tenant_id, "i": inc.id, "m": machine_id, "l": line_id, "u": s.user_id})
    ev = c.get(f"/lines/{line_id}/evidence").json()
    assert [i["title"] for i in ev["items"]] == ["Jam 8D"] and ev["items"][0]["approved"] is True
    cov = {(x["standard"], x["clause"]): x["records"] for x in ev["coverage"]}
    assert cov[("IATF 16949:2016", "10.2.3")] == 1 and cov[("ISO 9001:2015", "7.2")] == 0
    assert {x["kind"]: x["state"] for x in ev["sources"]}["problem_report"] == "ok"
    z = c.get(f"/lines/{line_id}/evidence.zip")
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
        assert set(zf.namelist()) == {"README.txt", "index.csv", "clauses.csv", "evidence.json", "audit.csv"}
        index = list(csv.DictReader(io.StringIO(zf.read("index.csv").decode())))
        assert {r["clause"] for r in index} == {"10.2", "10.2.3", "10.2.4"}
        assert "problem_report.approved" in zf.read("audit.csv").decode() or "problem_report.created" in \
            zf.read("audit.csv").decode()
    assert c.get(f"/lines/{uuid.uuid4()}/evidence").status_code == 404


def test_tenant_export_zip_has_tables_and_no_secrets(client, engine, tenants):
    from compliance_harness import line_machine
    from store import tenant_session

    c, who = client
    line_machine(engine, tenants[0], "Export me")
    with tenant_session(engine, *tenants[0]) as s:
        s.conn.execute(text("insert into api_key (id, tenant_id, name, prefix, hash, scopes, created_by) "
                            "values (:id, :t, 'k', 'ck_qqqqq', :h, '{}', :u)"),
                       {"id": uuid.uuid4(), "t": s.tenant_id, "h": "d" * 64, "u": s.user_id})
    r = c.post("/tenant/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        names = zf.namelist()
        assert "manifest.json" in names and "tables/machine.json" in names and "tables/audit_log.json" in names
        man = json.loads(zf.read("manifest.json"))
        assert man["tenant_id"] == tenants[0][0] and "hash" in man["dropped_columns"]["api_key"]
        assert any(m["name"] == "Export me" for m in json.loads(zf.read("tables/machine.json")))
        assert all(("d" * 64).encode() not in zf.read(n) for n in names)


def test_middleware_writes_to_the_real_audit_log(engine, tenants, monkeypatch):
    """Real authenticator path: AuditMiddleware + StoreAuditSink, as main.py will wire it."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.audit import AuditMiddleware, StoreAuditSink
    from api.core.auth import Authenticator, AuthConfig, Principal, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.core.request_id import RequestIdMiddleware
    from compliance_harness import line_machine
    from store import audit, tenant_session

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    tid, uid = tenants[0]

    class Fixed(Authenticator):
        def authenticate(self, request):
            return Principal("user", uid, tid, frozenset({"plant:read", "plant:write"}))

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.add_middleware(AuditMiddleware, sink=StoreAuditSink(engine))
    app.add_middleware(RequestIdMiddleware)
    app.include_router(loto_routes.router)
    app.dependency_overrides[get_authenticator] = lambda: Fixed(AuthConfig(app_env="prod"))
    c = TestClient(app, raise_server_exceptions=False)
    line_id, machine_id = line_machine(engine, tenants[0])
    r = c.put(f"/machines/{machine_id}/loto/template", headers={"X-Request-ID": "rq-mw-1"}, json={
        "energy_sources": [{"kind": "electrical", "label": "Main", "isolation_point": "Q1"}], "note": "secret-note"})
    assert r.status_code == 200
    with tenant_session(engine, tid, uid) as s:
        api_rows = audit.search(s, audit.AuditFilter(q="rq-mw-1")).items
        db_rows = audit.search(s, audit.AuditFilter(machine_id=machine_id, source="db")).items
    assert len(api_rows) == 1
    e = api_rows[0]
    assert (e.source, e.method, e.route, e.status_code, str(e.user_id)) == (
        "api", "PUT", "/machines/{machine_id}/loto/template", 200, uid)
    assert e.machine_id == machine_id and e.target_table == "machines" and e.target_id == str(machine_id)
    assert "secret-note" not in json.dumps(e.detail)
    assert [x.action for x in db_rows] == ["loto_template.created"] and db_rows[0].line_id == line_id
