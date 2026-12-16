"""Brief 224 routes without a database: a small in-memory store behind the real formulas."""
from contextlib import contextmanager
from datetime import date, datetime, timezone
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.routes import kpi_library as routes
from store.kpi_values import KpiValue

NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
HEADERS = {"X-API-Key": "secret"}
LINE = "00000000-0000-4000-8000-000000000001"
BODY = {"name": "Scrap per good unit", "definition": "Scrapped units for each good unit.", "department_key": "quality",
        "direction": "down", "op": "ratio", "measures": ["scrap_count", "good_count"]}


class FakeStore:
    def __init__(self):
        self.custom: list[dict] = []
        self.saved: list = []

    def latest(self, s, *, kpi_key=None, **_):
        rows = [KpiValue("oee", "line", LINE, date(2026, 12, 14), 66.0, "live", 100.0, "", owner_name="Line 1",
                         parts={"planned_production_minutes": 100, "run_minutes": 80, "ideal_minutes": 70,
                                "good_count": 90, "total_count": 100}),
                KpiValue("schedule_attainment", "line", LINE, date(2026, 12, 14), None, "no_data", 0.0,
                         "Fed by a schedule.", owner_name="Line 1")]
        return [r for r in rows if kpi_key in (None, r.kpi_key)]

    def kpi_series(self, s, key, kind, owner, weeks):
        return self.latest(s, kpi_key=key)

    def computed_at(self, s):
        return NOW

    def custom_specs(self, s):
        return self.custom

    def load_data(self, s, *, now, weeks):
        return {"plants": [NS(id="p", name="North")], "lines": [NS(id=LINE, name="Line 1", plant_id="p")],
                "runs": [NS(line_id=LINE, machine_id=None, shift="A", good=900, scrap=90, ideal_cycle_seconds=20.0,
                            started_at=datetime(2026, 11, 3, 6, tzinfo=timezone.utc),
                            ended_at=datetime(2026, 11, 3, 14, tzinfo=timezone.utc))], "trust_inputs": []}

    def create_custom(self, s, **fields):
        self.custom.append({"key": "custom_0123456789", **fields})
        return "custom_0123456789"

    def save_values(self, s, values):
        self.saved = list(values)
        return len(self.saved)

    def goal_statuses(self, s):
        return None

    def work_counts(self, s):
        return None


@pytest.fixture
def store(monkeypatch):
    fake = FakeStore()

    @contextmanager
    def session(principal):
        yield NS(tenant_id="t", user_id="u")

    monkeypatch.setenv("INGEST_API_KEY", "secret")
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.setattr(routes, "_store", lambda: fake)
    monkeypatch.setattr(routes, "tenant_db", session)
    monkeypatch.setattr(routes, "_is_admin", lambda s: True)
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    return fake


@pytest.fixture
def client(store):
    return TestClient(app, raise_server_exceptions=False)


def test_library_lists_every_kpi_with_its_citation_and_status_counts(client):
    body = client.get("/kpi-library", headers=HEADERS).json()
    assert len(body["departments"]) == 8 and body["can_admin"] is True
    by = {k["key"]: k for k in body["kpis"]}
    assert "ISO 22400-2" in by["oee"]["source"] and by["oee"]["counts"]["live"] == 1
    assert by["schedule_attainment"]["counts"]["no_data"] == 1


def test_detail_shows_owners_trend_and_the_inputs(client):
    got = client.get("/kpi-library/oee", headers=HEADERS).json()
    assert got["selected_owner_id"] == LINE and got["trend"][0]["value"] == 66.0
    assert "run minutes 80" in got["owners"][0]["inputs"]
    empty = client.get("/kpi-library/schedule_attainment", headers=HEADERS).json()["owners"][0]
    assert empty["value"] is None and empty["status"] == "no_data" and empty["feed_hint"]
    assert client.get("/kpi-library/nope", headers=HEADERS).status_code == 404


def test_custom_needs_a_definition_previews_last_month_and_saves(client, store):
    bad = client.post("/kpi-library/custom/preview", headers=HEADERS, json={**BODY, "definition": "x"})
    assert bad.status_code == 422 and "Write what this KPI means" in bad.json()["detail"]
    seen = client.post("/kpi-library/custom/preview", headers=HEADERS, json=BODY).json()
    assert seen["month_start"] == "2026-11-01" and seen["owners"][0]["value"] == 0.1
    made = client.post("/kpi-library/custom", headers=HEADERS, json=BODY)
    assert made.status_code == 201 and made.json()["custom"] is True
    assert made.json()["definition"] == BODY["definition"]
    assert any(v.kpi_key == "custom_0123456789" for v in store.saved)


def test_needs_a_key(client):
    assert client.get("/kpi-library").status_code == 401
