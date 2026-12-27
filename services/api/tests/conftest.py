from pathlib import Path

import pytest

from downtime_fake import _downtime_reads_the_faked_stop_log  # noqa: F401 - autouse fixture
from fastapi.testclient import TestClient

from api.main import app

FIXTURE = Path(__file__).parent / "fixtures" / "sample_controller.L5X"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("INGEST_API_KEY", "secret")
    monkeypatch.delenv("APP_ENV", raising=False)
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def headers():
    return {"X-API-Key": "secret"}


@pytest.fixture
def l5x_bytes():
    return FIXTURE.read_bytes()
