"""Brief 295: audit-log export routes, sign-in events and retention, over a fake store."""
from __future__ import annotations

import csv
import io
import json
from contextlib import contextmanager
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core import security_routes as sr
from api.core.auth import Principal, require
from api.core.errors import ErrorMiddleware, install_error_handlers


class Entry:
    def __init__(self, id, action, method, route, source="api"):
        self.id, self.action, self.method, self.route, self.source = id, action, method, route, source
        self.at = datetime(2026, 12, 1, 8, id, tzinfo=timezone.utc)
        self.user_id, self.status_code, self.request_id = "u1", 200, f"rq{id}"
        self.detail = {"ip": "10.0.0.1"}
        self.line_id = self.machine_id = self.target_table = self.target_id = None


class FakeRepo:
    def __init__(self):
        self.entries = [Entry(1, "PUT /settings/permissions", "PUT", "/settings/permissions"),
                        Entry(2, "POST /tickets", "POST", "/tickets"),
                        Entry(3, "auth.sign_in", None, None, source="app")]
        self.recorded: list[dict] = []
        self.retention = 730

    def entries_for(self, principal, since, until):
        return list(self.entries)

    def record(self, principal, action, **kw):
        self.recorded.append({"action": action, **kw})

    def get_retention(self, principal): return self.retention

    def set_retention(self, principal, days):
        self.retention = days
        return days


@pytest.fixture
def setup():
    import time
    repo = FakeRepo()
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(sr.router)
    who = {"p": Principal("user", "u1", "t1", frozenset({"plant:read", "plant:write"}))}
    app.dependency_overrides[sr.get_repo] = lambda: repo
    app.dependency_overrides[sr.admin_principal] = lambda: who["p"]
    app.dependency_overrides[sr.fresh_admin_principal] = lambda: who["p"]
    app.dependency_overrides[sr.user_principal] = lambda: who["p"]
    return TestClient(app, raise_server_exceptions=False), repo, who


def test_csv_export_lists_only_security_rows_and_is_itself_audited(setup):
    c, repo, _ = setup
    r = c.get("/security/audit-log/export?format=csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'attachment; filename="audit-log-' in r.headers["content-disposition"]
    assert r.headers["x-retention-days"] == "730" and r.headers["cache-control"] == "no-store"
    rows = list(csv.reader(io.StringIO(r.text)))
    assert [row[2] for row in rows[1:]] == ["sign_in", "permission_change"]
    assert repo.recorded[-1]["action"] == "audit_log.export"
    assert repo.recorded[-1]["detail"]["format"] == "csv" and repo.recorded[-1]["detail"]["rows"] == 2


def test_json_export_and_category_filter(setup):
    c, repo, _ = setup
    r = c.get("/security/audit-log/export?format=json&category=sign_in")
    doc = r.json()
    assert r.status_code == 200 and doc["count"] == 1 and doc["entries"][0]["category"] == "sign_in"
    assert doc["tenant_id"] == "t1" and doc["retention_days"] == 730


def test_bad_format_or_category_is_a_422(setup):
    c, *_ = setup
    assert c.get("/security/audit-log/export?format=xml").status_code == 422
    assert c.get("/security/audit-log/export?category=everything").status_code == 422


def test_sign_in_event_is_recorded_without_secrets(setup):
    c, repo, _ = setup
    r = c.post("/security/sign-in-events", json={"method": "sso"})
    assert r.status_code == 201
    assert repo.recorded[-1]["action"] == "auth.sign_in" and repo.recorded[-1]["detail"]["method"] == "sso"
    assert c.post("/security/sign-in-events", json={"method": "carrier-pigeon"}).status_code == 422


def test_retention_get_and_put_with_floor(setup):
    c, repo, _ = setup
    assert c.get("/security/audit-log/retention").json() == {"audit_retention_days": 730, "min_days": 365}
    assert c.put("/security/audit-log/retention", json={"audit_retention_days": 1095}).json()[
        "audit_retention_days"] == 1095
    assert c.put("/security/audit-log/retention", json={"audit_retention_days": 30}).status_code == 422
    assert repo.recorded[-1]["action"] == "audit_log.retention_changed"
    assert repo.recorded[-1]["detail"] == {"before": 730, "after": 1095}


def test_routes_declare_admin_and_reauth_dependencies():
    from fastapi.routing import APIRoute
    deps = {}
    for r in sr.router.routes:
        if isinstance(r, APIRoute):
            deps[(tuple(sorted(r.methods))[0], r.path)] = {d.call for d in r.dependant.dependencies}
    assert sr.admin_principal in deps[("GET", "/security/audit-log/retention")]
    assert sr.fresh_admin_principal in deps[("PUT", "/security/audit-log/retention")]
    assert sr.fresh_admin_principal in deps[("GET", "/security/audit-log/export")]  # exports need re-auth too
