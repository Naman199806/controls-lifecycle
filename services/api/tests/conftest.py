from pathlib import Path

import pytest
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


@pytest.fixture(autouse=True)
def _downtime_reads_the_faked_stop_log(monkeypatch):
    """Brief 357: every downtime number comes through ``store.downtime``. Where a test runs on a fake session (no
    database), that read is built from the stop log the test already fakes in ``store.kpis``; it has no work orders."""
    from store import downtime as read

    real_lines, real_line = read.records, read.line_records

    def fake_line(s, line_id, start, end, *, now=None):
        if hasattr(s, "conn"):
            return real_line(s, line_id, start, end, now=now)
        import store

        try:
            events = list(store.kpis.events_for_line(s, line_id, start, end))
        except AttributeError:      # a test with no stop log at all
            events = []
        try:
            orders = list(store.pilot.line_work_orders(s, line_id, since=start, until=end))
        except Exception:  # noqa: BLE001 - a test that fakes no work orders
            orders = []
        opened = [o.opened_at for o in orders]
        return read.LineStops(events=events, log_first=min((e.started_at for e in events), default=None),
                              log_until=max((e.ended_at for e in events), default=None), orders=orders,
                              orders_first=min(opened, default=None), orders_until=max(opened, default=None))

    def fake_lines(s, line_ids, start, end, *, now=None):
        if hasattr(s, "conn"):
            return real_lines(s, line_ids, start, end, now=now)
        return {line: fake_line(s, line, start, end) for line in line_ids}

    monkeypatch.setattr(read, "line_records", fake_line)
    monkeypatch.setattr(read, "records", fake_lines)
