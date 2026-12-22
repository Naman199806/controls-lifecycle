"""Security regression: /metrics and /ready exposure, and no secrets in logs (no finding)."""
import logging

import pytest
from fastapi.testclient import TestClient

TOKEN = ".".join(["ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "JzdWIiOiJ4In0", "SECRETSIGNATURE"])   # built from parts
API_KEY = "_".join(["sk", "live", "SUPERSECRETKEY123"])


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(record.getMessage() + " " + repr(record.__dict__))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("INGEST_API_KEY", "legacy-secret")
    monkeypatch.delenv("APP_ENV", raising=False)
    from api.main import app
    return TestClient(app)


@pytest.fixture
def captured():
    h = _Capture()
    loggers = [logging.getLogger(n) for n in ("", "api", "api.access", "api.auth")]
    for lg in loggers:
        lg.addHandler(h)
    yield h
    for lg in loggers:
        lg.removeHandler(h)


def test_metrics_not_public(client):
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 401
    assert client.get("/metrics", headers={"X-API-Key": API_KEY}).status_code == 401


def test_ready_failure_leaks_only_check_names(client):
    def boom():
        raise RuntimeError("postgresql://admin:hunter2@db.internal:5432/app refused")

    client.app.state.readiness.register("zz_sec_db", boom)
    try:
        r = client.get("/ready")
    finally:
        client.app.state.readiness._checks.pop("zz_sec_db", None)
    assert r.status_code == 503
    assert "zz_sec_db" in r.text
    assert "hunter2" not in r.text and "db.internal" not in r.text


def test_logs_never_contain_tokens_keys_or_query(client, captured):
    client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"})
    client.get("/metrics", headers={"X-API-Key": API_KEY})
    client.get(f"/metrics?api_key={API_KEY}&token={TOKEN}")
    blob = "\n".join(captured.lines)
    assert captured.lines, "expected access/auth log records"
    assert "SECRETSIGNATURE" not in blob
    assert API_KEY not in blob
