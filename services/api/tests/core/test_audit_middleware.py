"""api.core.audit (brief 101): one audit event per mutating request; never a body, query string or secret."""
from __future__ import annotations

import logging

import pytest
from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.core.audit import AuditEvent, AuditMiddleware, LogAuditSink, MemoryAuditSink, audit_event_for
from api.core.auth import AuthConfig, Authenticator, get_authenticator, require
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.core.request_id import RequestIdMiddleware

TENANT = "00000000-0000-0000-0000-0000000000a1"
USER = "00000000-0000-0000-0000-00000000aaaa"
LINE = "0190d0a8-6a1e-7c2b-9a3e-0000000000f1"


def make(sink):
    r = APIRouter()

    @r.post("/lines/{line_id}/loto")
    def lock(line_id: str, body: dict, p=Depends(require("plant:write"))):
        return {"ok": True}

    @r.put("/settings/compliance")
    def settings(body: dict, p=Depends(require("plant:write"))):
        return body

    @r.delete("/api-keys/{key_id}")
    def revoke(key_id: str, p=Depends(require("plant:write"))):
        raise HTTPException(404, "nope")

    @r.get("/lines/{line_id}/loto")
    def read(line_id: str, p=Depends(require("plant:read"))):
        return []

    @r.post("/public/thing")
    def public(body: dict):
        return {}

    @r.post("/collector/samples")
    def samples(body: dict, p=Depends(require("plant:write"))):
        return {}

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.add_middleware(AuditMiddleware, sink=sink)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(r)
    from api.core.auth import Principal

    class Fixed(Authenticator):
        def authenticate(self, request):
            return Principal("user", USER, TENANT, frozenset({"plant:read", "plant:write"}))

    app.dependency_overrides[get_authenticator] = lambda: Fixed(AuthConfig(app_env="prod"))
    return TestClient(app, raise_server_exceptions=False)


def test_mutating_request_is_recorded_with_actor_route_target_and_request_id():
    sink = MemoryAuditSink()
    c = make(sink)
    r = c.post(f"/lines/{LINE}/loto?token=s3cret", json={"password": "hunter2", "reason": "x"},
               headers={"X-Request-ID": "req-abc", "Authorization": "Bearer t0ken"})
    assert r.status_code == 200
    assert len(sink.events) == 1
    e = sink.events[0]
    assert (e.tenant_id, e.user_id, e.method, e.route, e.status_code, e.request_id) == (
        TENANT, USER, "POST", "/lines/{line_id}/loto", 200, "req-abc")
    assert e.action == "POST /lines/{line_id}/loto"
    assert e.line_id == LINE and e.target_table == "lines" and e.target_id == LINE
    dumped = repr(e)
    for secret in ("hunter2", "s3cret", "t0ken", "password"):
        assert secret not in dumped


def test_reads_public_and_collector_routes_are_not_recorded():
    sink = MemoryAuditSink()
    c = make(sink)
    assert c.get(f"/lines/{LINE}/loto").status_code == 200
    assert c.post("/public/thing", json={}).status_code == 200
    assert c.post("/collector/samples", json={}).status_code == 200
    assert sink.events == []


def test_failed_requests_keep_their_status_code():
    sink = MemoryAuditSink()
    c = make(sink)
    assert c.delete("/api-keys/k1").status_code == 404
    assert c.put("/settings/compliance", json={"audit_retention_days": 400}).status_code == 200
    assert [(e.method, e.route, e.status_code, e.target_id) for e in sink.events] == [
        ("DELETE", "/api-keys/{key_id}", 404, "k1"), ("PUT", "/settings/compliance", 200, None)]


def test_a_broken_sink_never_breaks_the_request(caplog):
    class Boom:
        def write(self, event):
            raise RuntimeError("db down")

    c = make(Boom())
    with caplog.at_level(logging.WARNING, logger="api.audit"):
        assert c.post(f"/lines/{LINE}/loto", json={}).status_code == 200
    assert any("audit write failed" in r.getMessage() for r in caplog.records)


def test_log_sink_writes_a_json_safe_line(caplog):
    e = AuditEvent(tenant_id=TENANT, user_id=USER, principal_kind="user", method="POST", route="/x/{id}",
                   action="POST /x/{id}", status_code=201, request_id="r1", target_table="x", target_id="1",
                   line_id=None, machine_id=None)
    with caplog.at_level(logging.INFO, logger="api.audit"):
        LogAuditSink().write(e)
    rec = next(r for r in caplog.records if r.getMessage() == "audit")
    assert rec.route == "/x/{id}" and rec.status_code == 201


@pytest.mark.parametrize("route,params,expect", [
    ("/machines/{machine_id}/loto", {"machine_id": "m1"}, ("machines", "m1", None, "m1")),
    ("/lines/{id}/kpis", {"id": "l1"}, ("lines", "l1", "l1", None)),
    ("/incidents/{incident_id}/events", {"incident_id": "i1"}, ("incidents", "i1", None, None)),
    ("/settings/compliance", {}, (None, None, None, None)),
])
def test_target_from_route_template(route, params, expect):
    e = audit_event_for(method="POST", route=route, path_params=params, status_code=200, request_id=None,
                        principal=None)
    assert e is None  # no principal: nothing to attribute
    from api.core.auth import Principal

    e = audit_event_for(method="POST", route=route, path_params=params, status_code=200, request_id=None,
                        principal=Principal("user", USER, TENANT, frozenset()))
    assert (e.target_table, e.target_id, e.line_id, e.machine_id) == expect
