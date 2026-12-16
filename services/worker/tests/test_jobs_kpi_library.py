"""Brief 224: the scheduled recompute runs each company in its own session; one failure never stops the rest."""
from contextlib import contextmanager

import store as store_pkg
from store import kpi_values
from worker import jobs_kpi_library as job
from worker.app import app


def test_one_failing_company_is_skipped(monkeypatch):
    @contextmanager
    def fake_session(*args):
        yield args

    monkeypatch.setattr(store_pkg, "service_session", fake_session)
    monkeypatch.setattr(store_pkg, "tenant_session", fake_session)
    monkeypatch.setattr(kpi_values, "targets", lambda ss: [("bad", "admin"), ("good", "admin")])

    def refresh(s, now):
        if s[1] == "bad":
            raise RuntimeError("boom")
        return 7

    assert job.refresh_all(None, refresh=refresh) == {"tenants": 1, "failed": 1, "values": 7}


def test_it_is_on_the_schedule():
    assert app.conf.beat_schedule["kpi-library"]["task"] == "worker.refresh_kpi_values"
    assert "worker.jobs_kpi_library" in app.conf.include
