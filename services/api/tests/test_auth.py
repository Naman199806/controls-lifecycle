from fastapi.testclient import TestClient

from api.main import app


def up(c, headers):
    return c.post("/ingest/file", headers=headers, files={"file": ("a.csv", b"x")})


def test_missing_key_401(client):
    assert up(client, {}).status_code == 401


def test_wrong_key_401(client):
    assert up(client, {"X-API-Key": "nope"}).status_code == 401


def test_right_key_passes_auth(client, headers):
    assert up(client, headers).status_code == 422


def test_unset_key_dev_skips(monkeypatch):
    monkeypatch.delenv("INGEST_API_KEY", raising=False)
    monkeypatch.setenv("APP_ENV", "dev")
    assert up(TestClient(app), {}).status_code == 422


def test_unset_key_non_dev_fails_closed(monkeypatch):
    monkeypatch.delenv("INGEST_API_KEY", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    assert up(TestClient(app), {}).status_code == 401  # fail closed: AUTH_INVALID


def test_health_needs_no_key(client):
    assert client.get("/health").status_code == 200
