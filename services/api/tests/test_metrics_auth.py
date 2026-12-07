"""/metrics exposes operational data: it must never be public."""
from fastapi.testclient import TestClient


def test_metrics_requires_auth(monkeypatch):
    monkeypatch.setenv("INGEST_API_KEY", "secret")
    monkeypatch.delenv("APP_ENV", raising=False)
    from api.main import app

    c = TestClient(app)
    assert c.get("/metrics").status_code == 401
    r = c.get("/metrics", headers={"X-API-Key": "secret"})  # legacy key has every scope
    assert r.status_code == 200
