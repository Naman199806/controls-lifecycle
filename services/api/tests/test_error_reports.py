"""Brief 279: error reports are grouped, bounded, carry the request id and never hold personal data."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core import error_reports as er
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.core.request_id import RequestIdMiddleware, request_id_var, tenant_id_var

RID = "0198f2a4-7c3e-7b1a-8f00-1234567890ab"
T = "00000000-0000-0000-0000-0000000000a1"


def fresh():
    return er.reset_error_log()


def test_same_bug_with_other_ids_is_one_group():
    log = fresh()
    log.add(source="web", error_type="TypeError", route="/lines/0198f2a4-7c3e-7b1a-8f00-1234567890ab/hub",
            message="cannot read 12 of undefined")
    log.add(source="web", error_type="TypeError", route="/lines/0198f2a4-7c3e-7b1a-8f00-aaaaaaaaaaaa/hub",
            message="cannot read 97 of undefined")
    g = log.groups()
    assert len(g) == 1 and g[0]["count"] == 2 and g[0]["route"] == "/lines/:id/hub"


def test_different_routes_are_different_groups():
    log = fresh()
    log.add(source="api", error_type="KeyError", route="/a", message="x", where="f.py:g")
    log.add(source="api", error_type="KeyError", route="/b", message="x", where="f.py:g")
    assert len(log.groups()) == 2


def test_fields_are_scrubbed_on_the_way_in():
    log = fresh()
    log.add(source="web", error_type="Error", route="/p?token=zzz", message="bad for sam@example.test at 10.1.2.3",
            request_id=RID, tenant_id=T)
    blob = str(log.groups())
    assert "sam@example.test" not in blob and "10.1.2.3" not in blob and "token" not in blob and RID in blob


def test_invalid_request_id_is_dropped():
    log = fresh()
    log.add(source="web", error_type="E", route="/", message="m", request_id="bad id; drop table")
    assert log.groups()[0]["request_ids"] == []


def test_bounded_groups_and_request_ids():
    log = er.ErrorLog(max_groups=3)
    for i in range(10):
        log.add(source="api", error_type=f"E{i}", route="/r", message="m", where=str(i))
    assert len(log.groups(100)) == 3
    for i in range(20):
        log.add(source="api", error_type="E9", route="/r", message="m", where="9", request_id=f"r{i}")
    assert len(log.groups(1)[0]["request_ids"]) == er.KEEP_REQUEST_IDS


def test_newest_first_and_by_tenant():
    t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
    clock = iter(t0 + timedelta(minutes=i) for i in range(10))
    log = er.ErrorLog(now=lambda: next(clock))
    log.add(source="api", error_type="Old", route="/a", message="m", tenant_id=T)
    log.add(source="api", error_type="New", route="/b", message="m")
    assert [g["error_type"] for g in log.groups()] == ["New", "Old"]
    assert log.count_for_tenant(T) == 1 and log.total() == 2


def test_unhandled_api_error_is_reported_with_request_id_and_no_secrets():
    log = fresh()
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.add_middleware(RequestIdMiddleware)

    @app.get("/boom/{n}")
    def boom(n: int):
        tenant_id_var.set(T)
        raise RuntimeError("db password=hunter2 for sam@example.test refused")

    r = TestClient(app, raise_server_exceptions=False).get("/boom/7", headers={"X-Request-ID": "req-abc-1"})
    assert r.status_code == 500 and "hunter2" not in r.text
    g = log.groups()
    assert len(g) == 1 and g[0]["source"] == "api" and g[0]["route"] == "/boom/{n}"
    assert g[0]["request_ids"] == ["req-abc-1"] and g[0]["code"] == "INTERNAL"
    assert "hunter2" not in str(g) and "sam@example.test" not in str(g)


def test_4xx_is_not_an_error_report():
    log = fresh()
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    TestClient(app, raise_server_exceptions=False).get("/missing")
    assert log.groups() == []


def test_capture_never_raises_when_reporting_breaks(monkeypatch):
    from api.core import errors

    monkeypatch.setattr(er, "capture_exception", lambda *a, **k: 1 / 0)
    assert errors.exception_response(RuntimeError("x")).status_code == 500
