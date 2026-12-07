import json
import re

import pytest
from fastapi.testclient import TestClient

from api.core.request_id import is_valid_request_id, new_request_id
from api.core.settings import Settings, SettingsError, load_settings
from conftest import make_app


def lines(stream):
    return [json.loads(l) for l in stream.getvalue().splitlines() if l.strip()]


# --- request id
def test_request_id_generated(client):
    rid = client.get("/ok").headers["x-request-id"]
    assert re.fullmatch(r"[0-9a-f-]{36}", rid) and rid[14] == "7"


def test_request_id_propagated(client):
    assert client.get("/ok", headers={"X-Request-ID": "abc-123_X"}).headers["x-request-id"] == "abc-123_X"


@pytest.mark.parametrize("bad", ["a" * 65, "has space", "semi;colon", "ünï"])
def test_request_id_invalid_replaced(client, bad):
    try:
        r = client.get("/ok", headers={"X-Request-ID": bad})
    except Exception:
        pytest.skip("client cannot send header")
    assert r.headers["x-request-id"] != bad and is_valid_request_id(r.headers["x-request-id"])


def test_request_id_on_error_responses_and_unique(client):
    assert client.get("/crash").headers["x-request-id"]
    assert new_request_id() != new_request_id()


# --- logging
def test_access_log_json_and_redaction(client, log_stream):
    import logging
    r = client.get("/ok", headers={"X-Request-ID": "rid-1"})
    logging.getLogger("api").info("evt", extra={"api_key": "SECRET", "nested": {"Authorization": "x", "a": 1}})
    recs = lines(log_stream)
    acc = next(x for x in recs if x["event"] == "request")
    for f in ("ts", "level", "service", "request_id", "tenant_id", "event", "duration_ms", "code", "method", "path", "status"):
        assert f in acc
    assert acc["request_id"] == "rid-1" and acc["status"] == 200 and acc["service"] == "api"
    assert len([x for x in recs if x["event"] == "request"]) == 1
    ev = next(x for x in recs if x["event"] == "evt")
    assert ev["api_key"] == "[REDACTED]" and ev["nested"]["Authorization"] == "[REDACTED]" and ev["nested"]["a"] == 1
    assert "SECRET" not in log_stream.getvalue() and r.status_code == 200


def test_crash_logged_without_trace_and_code(client, log_stream):
    client.get("/crash")
    text = log_stream.getvalue()
    assert "passwd" not in text
    acc = next(x for x in lines(log_stream) if x["event"] == "request")
    assert acc["status"] == 500 and acc["code"] == "INTERNAL"


# --- errors
def test_app_error_mapping(client):
    r = client.get("/app-error/AI_PROVIDER_NOT_CONFIGURED")
    assert r.status_code == 503
    e = r.json()["error"]
    assert e["code"] == "AI_PROVIDER_NOT_CONFIGURED" and e["request_id"] == r.headers["x-request-id"]


def test_unknown_code_is_500_known_prefix(client):
    assert client.get("/app-error/PARSER_NEW_THING").status_code == 422
    assert client.get("/app-error/WHO_KNOWS").status_code == 500


def test_http_exception_keeps_detail_adds_request_id(client):
    r = client.get("/http")
    assert r.status_code == 404
    body = r.json()
    assert body["detail"] == "nope" and body["error"]["code"] == "NOT_FOUND"
    assert body["error"]["request_id"] == r.headers["x-request-id"]


def test_validation_error(client):
    r = client.post("/body", json={"n": "x"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "REQUEST_INVALID"
    assert r.json()["error"]["request_id"]


def test_unknown_error_no_leak(client):
    r = client.get("/crash")
    assert r.status_code == 500
    assert r.json()["error"] == {"code": "INTERNAL", "message": "Internal error", "request_id": r.headers["x-request-id"]}
    assert "passwd" not in r.text


def test_unmatched_route_is_http_passthrough(client):
    assert client.get("/nothing").status_code == 404


# --- rate limit
def test_rate_limit_429_and_reset():
    t = {"now": 0.0}
    app = make_app(RATE_LIMIT_PER_MIN=2, _clock=lambda: t["now"])
    c = TestClient(app)
    assert c.get("/ok").status_code == 200
    assert c.get("/ok").status_code == 200
    r = c.get("/ok")
    assert r.status_code == 429 and r.json()["error"]["code"] == "RATE_LIMITED"
    assert int(r.headers["retry-after"]) >= 1 and r.headers["x-request-id"]
    assert c.get("/health").status_code == 200  # exempt
    t["now"] += 31  # refills >= 1 token
    assert c.get("/ok").status_code == 200


def test_rate_limit_per_api_key():
    t = {"now": 0.0}
    c = TestClient(make_app(RATE_LIMIT_PER_MIN=1, _clock=lambda: t["now"]))
    assert c.get("/ok", headers={"X-API-Key": "a"}).status_code == 200
    assert c.get("/ok", headers={"X-API-Key": "a"}).status_code == 429
    assert c.get("/ok", headers={"X-API-Key": "b"}).status_code == 200


# --- health
def test_health_and_ready_default(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").status_code == 200


def test_ready_failing_check(client):
    ready = client.app.state.readiness
    ready.register("db", lambda: True)
    ready.register("redis", lambda: False)

    async def boom():
        raise ConnectionError("x")

    ready.register("queue", boom)
    r = client.get("/ready")
    assert r.status_code == 503 and r.json()["failing"] == ["queue", "redis"]


# --- settings
def test_settings_defaults_and_parsing(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("REDIS_URL", "")
    s = Settings(_env_file=None)
    assert s.CORS_ORIGINS == ["http://a.test", "http://b.test"] and s.LOG_LEVEL == "DEBUG" and s.REDIS_URL is None


def test_settings_fail_fast(monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "0")
    monkeypatch.setenv("APP_ENV", "bogus")
    with pytest.raises(SettingsError) as e:
        load_settings()
    assert "MAX_UPLOAD_MB" in str(e.value) and "APP_ENV" in str(e.value)
