"""E2E (brief 226): manager views on real Postgres with row-level security.

The org chart, goals and KPIs (223-225) are stand-ins that follow docs/org-contract.md; projects, tickets, the shared
1:1 notes, the weekly-note opt-in and the worker's note are real. A manager sees their report's work, a peer gets 404,
the two people share one notes field and nobody else can read it, even with a direct query. Read-only toward plant
systems. Skips without STORE_TEST_DATABASE_URL (one fresh database per module).
"""
from __future__ import annotations

import os
import sys
import traceback
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
UTC = timezone.utc
TODAY = date(2026, 12, 14)                                       # a Monday
NOW = datetime(2026, 12, 14, 12, tzinfo=UTC)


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
        if raw.execute("select to_regclass('public.one_on_one')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0226_manager_views.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    with eng.begin() as conn:                    # Supabase's auth.users has it; the local shim does not
        conn.execute(text("alter table auth.users add column if not exists email text"))
    yield eng
    eng.dispose()


def test_manager_views_end_to_end(engine, monkeypatch):
    import store
    from store import manager_views as mv
    from v3_harness import make_client, principal
    from worker import jobs_my_team_note as job
    from worker.schedules import MemorySinks

    from api.routes import my_team as routes

    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("tenant", "boss", "mgr", "peer", "tech", "plant", "line", "project", "late", "secret")}
    reports = {ids["boss"]: [ids["mgr"], ids["peer"]], ids["mgr"]: [ids["tech"]]}

    def subtree(user_id, direct_only=False):
        out = list(reports.get(str(user_id), []))
        if not direct_only:
            for r in list(out):
                out += subtree(r)
        return out

    org = NS(subtree=subtree,
             department_of=lambda u: NS(id="d-maint", key="maintenance", name="Maintenance", scope="company",
                                        plant_id=None, hidden=False),
             manager_of=lambda u: next((m for m, rs in reports.items() if str(u) in rs), None))
    goals = NS(goals_for=lambda u: [NS(id="g1", kpi_key="mttr", project_id=ids["project"], owner_kind="person",
                                       owner_id=str(u), due=date(2027, 3, 31), status="off_track")]
               if str(u) == ids["tech"] else [],
               goals_under=lambda u: [], checkins=lambda g: [NS(created_at=NOW - timedelta(days=30), status="off_track",
                                                                note="parts late")])
    stubs = {"org": org, "goals": goals, "kpi_values": None}
    monkeypatch.setattr(mv, "_module", stubs.get)

    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        t = ids["tenant"]
        x("insert into tenant (id, name) values (:t, 'T')", t=t)
        for k, role in (("boss", "owner"), ("mgr", "member"), ("peer", "member"), ("tech", "member")):
            x("insert into auth.users (id) values (:u)", u=ids[k])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)", t=t, u=ids[k], r=role)
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Akron')", p=ids["plant"], t=t)
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Filler')", l=ids["line"], t=t, p=ids["plant"])
        x("insert into project (id, tenant_id, line_id, title, kind, owner_name, owner_id, status, due_date) values "
          "(:i, :t, :l, 'Capper fix', 'improvement', 'Tess', :o, 'in_progress', :d)",
          i=ids["project"], t=t, l=ids["line"], o=ids["tech"], d=TODAY - timedelta(days=3))
        x("insert into project_status_post (id, tenant_id, project_id, health, note, author_name, created_at) values "
          "(:i, :t, :p, 'off_track', 'no spare', 'Tess', :at)", i=new(), t=t, p=ids["project"], at=NOW - timedelta(days=1))
        for k, number, restricted in (("late", 1001, False), ("secret", 1002, True)):
            x("insert into ticket (id, tenant_id, plant_id, number, title, owner_id, owner_name, line_id, due_on, "
              "restricted, created_by_name) values (:i, :t, :p, :n, :k, :o, 'Tess', :l, :d, :r, 'Tess')",
              i=ids[k], t=t, p=ids["plant"], n=number, k=k, o=ids["tech"], l=ids["line"], d=TODAY - timedelta(days=2),
              r=restricted)

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "_today", lambda: TODAY)
    client, who = make_client(routes.router)

    def as_(name):
        who.current = principal(tenant=ids["tenant"], user=ids[name])
        return client

    row = as_("mgr").get("/my-team").json()["rows"][0]
    assert row["user_id"] == ids["tech"] and row["goals"]["off_track"] == 1
    assert row["overdue_tickets"] == 1 and row["projects_at_risk"] == 1          # the restricted ticket is not counted
    listed = as_("mgr").get("/my-team/projects").json()["projects"]
    assert [p["title"] for p in listed] == ["Capper fix"] and listed[0]["health"] == "off_track"
    assert listed[0]["goals"] and listed[0]["overdue"] is True
    assert as_("mgr").get("/my-team/rollup").json()["slips"]

    # a peer, and the person themselves, cannot open the prep page
    assert as_("peer").get(f"/my-team/one-on-one/{ids['tech']}").status_code == 404
    assert as_("tech").get(f"/my-team/one-on-one/{ids['mgr']}").status_code == 404

    saved = as_("mgr").put(f"/my-team/one-on-one/{ids['tech']}/notes", json={"notes": "spares"})
    assert saved.status_code == 200, saved.text
    mine = {n["leader_id"]: n for n in as_("tech").get("/my-team/shared-notes").json()["items"]}
    assert mine[ids["mgr"]]["notes"] == "spares"
    edited = as_("tech").put(f"/my-team/shared-notes/{ids['mgr']}",
                             json={"notes": "spares and PM", "updated_at": mine[ids["mgr"]]["updated_at"]})
    assert edited.status_code == 200, edited.text
    assert as_("mgr").put(f"/my-team/one-on-one/{ids['tech']}/notes", json={"notes": "stale"}).status_code == 409
    assert as_("mgr").post(f"/my-team/one-on-one/{ids['tech']}/met").status_code == 200
    with store.tenant_session(engine, ids["tenant"], ids["peer"]) as s:       # RLS, not only the route
        assert s.conn.execute(text("select count(*) from one_on_one")).scalar() == 0

    assert as_("mgr").put("/my-team/weekly-note", json={"enabled": True}).json() == {"enabled": True}
    assert as_("mgr").get("/my-team").json()["weekly_note"] is True
    real_log = job.logs.log_event                                             # the job logs only the error class:
    monkeypatch.setattr(job.logs, "log_event", lambda event, *a, **k: (       # show the traceback when this fails
        traceback.print_exc() if event.endswith("_failed") else None, real_log(event, *a, **k))[-1])
    stats = job.tick_all(engine, at=NOW, sink_factory=MemorySinks())
    assert stats.get("notes") == 1 and not stats.get("note_errors"), stats
    with engine.begin() as c:
        sent = c.execute(text("select subject, body from notification_delivery where user_id = :u and channel = 'in_app'"),
                         {"u": ids["mgr"]}).one()
    assert "1 goal off track" in sent.subject and "Capper fix" in sent.body
