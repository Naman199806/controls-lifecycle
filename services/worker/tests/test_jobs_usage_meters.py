"""Brief 217 worker: who gets a ticket, on a stand-in store (the real store and RLS: tests/e2e/test_usage_pm.py)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from uuid import uuid4

from worker import jobs_usage_meters as job
from worker.app import app

NOW = datetime(2026, 3, 10, 14, 0, tzinfo=timezone.utc)
M, ADMIN = uuid4(), uuid4()


def plan(title, **kw):
    d = dict(id=uuid4(), plant_id=uuid4(), title=title, every_run_hours=None, every_cycles=None, every_parts=None,
             every_days=None, base_on=NOW.date() - timedelta(days=10), base_run_hours=0.0, base_cycles=0.0,
             base_parts=0.0, ticket_id=None)
    d.update(kw)
    return NS(**d)


class Store:
    def __init__(self, plans, flagged=()):
        self.plans = plans
        self.meter = [NS(id=k, kind=k, check_reason="gap" if k in flagged else None) for k in ("run_hours", "parts")]
        self.made = []

    def list_plans(self, s, **kw):
        return NS(items=self.plans)

    def meters(self, s, ids):
        return self.meter

    def usage(self, s, ids, since):
        return {"run_hours": {NOW.date(): 120.0}, "parts": {NOW.date(): 120.0}}

    def warn_pct(self, s, plant_id):
        return 90

    def open_ticket(self, s, plan_id, *, by, why):
        if plan_id in self.made:
            return None
        self.made.append(plan_id)
        return {"why": why}


def test_due_plans_get_one_ticket_and_a_second_run_adds_none():
    st = Store([plan("due", every_run_hours=100), plan("not yet", every_run_hours=500), plan("calendar", every_days=10)])
    assert job.evaluate_plans(None, M, NOW, ADMIN, store=st) == 2
    assert job.evaluate_plans(None, M, NOW, ADMIN, store=st) == 0


def test_a_flagged_meter_suggests_but_the_calendar_still_creates():
    st = Store([plan("parts", every_parts=100), plan("parts or days", every_parts=100, every_days=5)], flagged=("parts",))
    assert job.evaluate_plans(None, M, NOW, ADMIN, store=st) == 1
    assert st.made == [st.plans[1].id]


def test_the_job_is_scheduled():
    assert app.conf.beat_schedule["usage-pm"]["task"] == "worker.refresh_usage_pm"
