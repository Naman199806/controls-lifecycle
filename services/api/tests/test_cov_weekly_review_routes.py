"""Coverage for api.routes.weekly_review: SqlSource.load over a faked store.weekly_review, the default clock and
source factory, plus tenant isolation and scope errors."""
from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
import store
from store.weekly_review import LineRef

from api.routes import weekly_review as routes
from cov267_api import install_session, make_client
from test_weekly_review_routes import inputs
from v3_harness import TENANT_B, USER_B, principal

TZ = "America/Chicago"
LINE, PLANT = uuid4(), uuid4()
NOW = datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc)


class FakeSw:
    def __init__(self):
        self.snap = None
        self.asked = []

    def line_ref(self, s, line_id):
        if s.tenant_id != "00000000-0000-0000-0000-0000000000a1" or line_id != LINE:
            raise store.StoreNotFound("line")
        return LineRef(LINE, PLANT, "Line 1", TZ, False)

    def read_inputs(self, s, line, *, start, end, due_before):
        self.asked.append((start, end, due_before))
        return inputs()

    def get_snapshot(self, s, line_id, monday):
        return self.snap

    def list_snapshots(self, s, line_id, limit):
        return [{"week_start": date(2026, 12, 7)}] if self.snap else []


@pytest.fixture
def env(monkeypatch):
    import store.weekly_review as sw_mod
    fake = FakeSw()
    for n in ("line_ref", "read_inputs", "get_snapshot", "list_snapshots"):
        monkeypatch.setattr(sw_mod, n, getattr(fake, n))
    install_session(monkeypatch)
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    c, who = make_client(routes.router)
    return c, who, fake


def test_sql_source_is_the_default():
    assert isinstance(routes._source(), routes.SqlSource)


def test_default_clock_is_utc_now():
    assert routes._now().tzinfo is not None


def test_live_week_through_sql_source(env):
    c, _, fake = env
    r = c.get(f"/lines/{LINE}/weekly-review")
    assert r.status_code == 200, r.text
    assert r.json()["source"] == "live" and fake.asked


def test_explicit_week_and_snapshot_through_sql_source(env):
    from rules import weekly_review as wr
    c, _, fake = env
    week = wr.week_for_monday(date(2026, 12, 7), TZ)
    fake.snap = {"report": wr.from_store(inputs(), week, generated_at=NOW), "frozen_at": NOW}
    b = c.get(f"/lines/{LINE}/weekly-review?week=2026-12-09").json()
    assert b["source"] == "snapshot" and b["weeks"][0]["snapshot"] is True


def test_unknown_line_is_404(env):
    c, _, _ = env
    assert c.get(f"/lines/{uuid4()}/weekly-review").status_code == 404


def test_other_tenant_cannot_see_the_line(env):
    c, who, _ = env
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert c.get(f"/lines/{LINE}/weekly-review").status_code == 404


def test_ownerless_key_is_403(env):
    c, who, _ = env
    who.current = principal(user=None)
    assert c.get(f"/lines/{LINE}/weekly-review").status_code == 403


def test_missing_scope_is_403_and_bad_uuid_422(env):
    c, who, _ = env
    assert c.get("/lines/not-a-uuid/weekly-review").status_code == 422
    who.current = principal(scopes=frozenset({"ingest:write"}))
    assert c.get(f"/lines/{LINE}/weekly-review").status_code == 403
