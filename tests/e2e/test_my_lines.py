"""E2E (brief 233): a line owner opens My lines. The org chart (223) says which lines are theirs; the card reads real
stops, tickets and projects; a line with no data says what to connect; they opt in and get Monday's message.

Real Postgres (STORE_TEST_DATABASE_URL; skips otherwise), the real migrations, routes, RLS and worker job. Synthetic
data, no LLM.
"""
from __future__ import annotations

import os
import sys
import traceback
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
NOW = datetime(2026, 12, 14, 14, 0, tzinfo=timezone.utc)          # a Monday, when the message goes out
TODAY = NOW.date()


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.owner_summary_optin')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0233_my_lines.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    with eng.begin() as conn:                    # Supabase's auth.users has it; the local shim does not
        conn.execute(text("alter table auth.users add column if not exists email text"))
    yield eng
    eng.dispose()


def test_my_lines_end_to_end(engine, monkeypatch):
    import store
    from store import org
    from v3_harness import make_client, principal
    from worker import jobs_my_lines as job
    from worker.schedules import MemorySinks

    from api.routes import my_lines as routes

    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("tenant", "admin", "owner", "plant", "busy", "bare", "machine", "other")}
    t = ids["tenant"]
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        x("insert into tenant (id, name) values (:t, 'T')", t=t)
        for k, role in (("admin", "owner"), ("owner", "member"), ("other", "member")):
            x("insert into auth.users (id) values (:u)", u=ids[k])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=t, u=ids[k], r=role)
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Akron')", p=ids["plant"], t=t)
        for k, name in (("busy", "Filler"), ("bare", "Packaging")):
            x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, :n)", l=ids[k], t=t, p=ids["plant"], n=name)
        x("insert into machine (id, tenant_id, line_id, name) values (:m, :t, :l, 'Capper')",
          m=ids["machine"], t=t, l=ids["busy"])
        for i, (days_ago, minutes) in enumerate([(0, 90)] + [(d, 20) for d in range(3, 12)]):
            start = NOW - timedelta(days=days_ago, hours=4)
            x("insert into downtime_event (tenant_id, machine_id, line_id, natural_key, started_at, ended_at, reason_text) "
              "values (:t, :m, :l, :k, :a, :b, 'Jam')", t=t, m=ids["machine"], l=ids["busy"], k=f"k{i}", a=start,
              b=start + timedelta(minutes=minutes))
        x("insert into ticket (id, tenant_id, plant_id, number, title, owner_id, owner_name, line_id, due_on, "
          "created_by_name) values (:i, :t, :p, 1001, 'Guard', :o, 'Casey', :l, :d, 'Casey')",
          i=new(), t=t, p=ids["plant"], o=ids["owner"], l=ids["busy"], d=TODAY - timedelta(days=2))
        x("insert into project (id, tenant_id, line_id, title, kind, owner_name, owner_id, status, due_date) values "
          "(:i, :t, :l, 'Capper fix', 'improvement', 'Casey', :o, 'in_progress', :d)",
          i=new(), t=t, l=ids["busy"], o=ids["owner"], d=TODAY - timedelta(days=3))

    with store.tenant_session(engine, t, ids["admin"]) as s:
        seat = org.create_position(s, title="Line lead", level="lead", department="production", user_id=ids["owner"],
                                   name="Casey")
        org.set_ownership(s, seat, [("line", ids["busy"]), ("line", ids["bare"])])

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    client, who = make_client(routes.router)
    client.app.dependency_overrides[routes.get_now] = lambda: NOW

    def as_(name):
        who.current = principal(tenant=t, user=ids[name])
        return client

    body = as_("owner").get("/my-lines")
    assert body.status_code == 200, body.text
    busy, bare = body.json()["lines"]
    assert (busy["name"], bare["name"]) == ("Filler", "Packaging")
    assert busy["owner"] == {"user_id": ids["owner"], "name": "Casey", "department": "Production"}
    assert busy["downtime"]["today"] == 90 and busy["biggest_loss"]["machine_name"] == "Capper"
    assert busy["stops_waiting"] > 0 and busy["overdue_tickets"]["count"] == 1
    assert busy["projects_at_risk"]["count"] == 1
    assert bare["has_data"] is False and bare["connect"]["href"].endswith("/data")

    tab = as_("owner").get(f"/my-lines/{ids['busy']}")
    assert tab.status_code == 200, tab.text
    assert [(p["name"], p["tie"]) for p in tab.json()["people"]] == [("Casey", "owner")]
    assert as_("other").get("/my-lines").json()["lines"] == []

    assert as_("owner").put("/my-lines/weekly-summary", json={"enabled": True}).json() == {"enabled": True}
    with store.tenant_session(engine, t, ids["other"]) as s:          # RLS, not only the route
        assert s.conn.execute(text("select count(*) from owner_summary_optin")).scalar() == 0

    real_log = job.logs.log_event                                     # the job logs only the error class:
    monkeypatch.setattr(job.logs, "log_event", lambda event, *a, **k: (  # show the traceback when this fails
        traceback.print_exc() if event.endswith("_failed") else None, real_log(event, *a, **k))[-1])
    stats = job.tick_all(engine, at=NOW, sink_factory=MemorySinks())
    assert stats.get("summaries") == 1 and not stats.get("summary_errors"), stats
    with engine.begin() as c:
        sent = c.execute(text("select subject, body from notification_delivery where user_id = :u and channel = 'in_app'"),
                         {"u": ids["owner"]}).one()
    assert sent.subject == "Your lines this week: 2" and "Filler" in sent.body and "Connect" in sent.body
