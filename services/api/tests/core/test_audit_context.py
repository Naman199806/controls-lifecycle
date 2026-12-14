"""api.core.audit_context (brief 206): IP and device type on audit rows, capped before/after summaries, no secrets."""
from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.testclient import TestClient

from api.core.audit import AuditMiddleware, MemoryAuditSink
from api.core.audit_context import clean_summary, client_detail, note_change
from api.core.auth import require
from api.core.request_id import RequestIdMiddleware


def scope(headers=(), client=("10.0.0.7", 5000)):
    return {"headers": [(k.encode(), v.encode()) for k, v in headers], "client": client}


def test_client_detail_uses_forwarded_ip_and_a_device_type_never_the_raw_agent():
    d = client_detail(scope([("x-forwarded-for", "203.0.113.9, 10.0.0.1"), ("user-agent", "Mozilla/5.0 (iPad; CPU OS 17_0)")]))
    assert d == {"ip": "203.0.113.9", "device": "tablet"}
    assert client_detail(scope()) == {"device": "unknown", "ip": "10.0.0.7"}
    assert "Mozilla" not in str(d)


def test_summary_is_capped_and_drops_secret_looking_keys():
    s = clean_summary({"role": "quality", "api_key": "sk-123", "token": "t", "n": 3, "long": "x" * 900, "ids": list(range(50)),
                       "nested": {"password": "p", "ok": True}})
    assert "api_key" not in s and "token" not in s and s["nested"] == {"ok": True}
    assert len(s["long"]) == 200 and len(s["ids"]) == 20 and s["n"] == 3


def test_the_middleware_records_ip_device_and_the_noted_change():
    sink = MemoryAuditSink()
    r = APIRouter()

    @r.put("/things/{thing_id}")
    def put(thing_id: str, request: Request, p=Depends(require("plant:write"))):
        note_change(request, before={"level": 1}, after={"level": 2}, token="never")
        return {}

    app = FastAPI()
    app.include_router(r)
    app.add_middleware(AuditMiddleware, sink=sink)
    app.add_middleware(RequestIdMiddleware)
    import os
    os.environ["APP_ENV"] = "dev"
    try:
        c = TestClient(app)
        assert c.put("/things/t1", headers={"User-Agent": "Mozilla/5.0 (Android 14) Mobile", "X-Forwarded-For": "198.51.100.4"}).status_code == 200
    finally:
        os.environ.pop("APP_ENV", None)
    (e,) = sink.events
    assert e.detail["device"] == "phone" and e.detail["ip"] == "198.51.100.4"
    assert e.detail["before"] == {"level": 1} and e.detail["after"] == {"level": 2} and "token" not in e.detail
