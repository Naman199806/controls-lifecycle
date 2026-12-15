"""E2E (brief 212): the weekly line review on real Postgres with row-level security.

A line in Chicago has five weeks of production rows and stops, a verified fix, tickets, a project past its date and a
published line-book change. The page's route reads the live review; the worker freezes it on Monday 06:00 plant time
(once, and a second tenant cannot see it); a late stop then shows as "changed since snapshot" while the meeting keeps
the frozen numbers. Read-only toward plant systems. Skips without STORE_TEST_DATABASE_URL (one fresh database per module).
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
UTC = timezone.utc
TZ = "America/Chicago"
MONDAY = date(2026, 12, 7)                      # the week under review (2026-W50)
READ = frozenset({"plant:read"})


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
        if raw.execute("select to_regclass('public.weekly_review_snapshot')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0212_weekly_review.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def u(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)


def test_review_snapshot_changes_and_isolation(engine, monkeypatch):
    import store
    from api.routes import weekly_review as routes
    from store import tickets, weekly_review as sw
    from v3_harness import make_client, principal
    from worker import jobs_weekly_review as job

    new = lambda: str(uuid.uuid4())  # noqa: E731
    ids = {k: new() for k in ("tenant", "other", "boss", "stranger", "plant", "line", "machine", "page", "change", "project")}
    t, ln, m = ids["tenant"], ids["line"], ids["machine"]
    with engine.begin() as c:
        x = lambda sql, **p: c.execute(text(sql), p)  # noqa: E731
        for k in ("tenant", "other"):
            x("insert into tenant (id, name) values (:t, :n)", t=ids[k], n=k)
        for k, tk in (("boss", "tenant"), ("stranger", "other")):
            x("insert into auth.users (id) values (:u)", u=ids[k])
            x("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')", t=ids[tk], u=ids[k])
        x("insert into plant (id, tenant_id, name) values (:p, :t, 'Lakeside')", p=ids["plant"], t=t)
        x("insert into line (id, tenant_id, plant_id, name) values (:l, :t, :p, 'Line 2')", l=ln, t=t, p=ids["plant"])
        x("insert into line_shift_calendar (line_id, tenant_id, tz, shifts) values (:l, :t, :tz, '[{\"name\":\"A\",\"start\":\"06:00\",\"end\":\"14:00\"}]')", l=ln, t=t, tz=TZ)
        x("insert into machine (id, tenant_id, line_id, name, criticality) values (:m, :t, :l, 'Filler', 5)", m=m, t=t, l=ln)
        # five weeks of production (Mon-Fri, one 8 h row a day) and one unplanned stop of the "JAM" fault each week
        for w in range(5):
            for d in range(5):
                start = datetime.combine(MONDAY - timedelta(days=7 * w) + timedelta(days=d), datetime.min.time(), tzinfo=UTC) + timedelta(hours=13)
                x("insert into production_run (tenant_id, line_id, natural_key, shift, started_at, ended_at, good_count, scrap_count, ideal_cycle_seconds) "
                  "values (:t, :l, :k, 'A', :a, :b, 1000, 50, 20)", t=t, l=ln, k=f"run-{w}-{d}", a=start, b=start + timedelta(hours=8))
            stop = datetime.combine(MONDAY - timedelta(days=7 * w), datetime.min.time(), tzinfo=UTC) + timedelta(hours=15)
            x("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, planned) "
              "values (:t, :l, :m, :k, :a, :b, 'JAM', false)", t=t, l=ln, m=m, k=f"stop-{w}", a=stop, b=stop + timedelta(minutes=40))
        x("insert into project (id, tenant_id, line_id, title, kind, owner_name, status, due_date) values (:i, :t, :l, 'New infeed guard', 'improvement', 'Ana', 'in_progress', '2026-12-01')",
          i=ids["project"], t=t, l=ln)
        x("insert into book_page (id, tenant_id, plant_id, line_id, kind, title) values (:i, :t, :p, :l, 'line', 'Line 2')", i=ids["page"], t=t, p=ids["plant"], l=ln)
        x("insert into book_change (id, tenant_id, plant_id, ref, kind, page_id, section_type, status, title, requested_by_name, published_at) "
          "values (:i, :t, :p, 'BC-1', 'make_general', :pg, 'procedure', 'published', 'New changeover steps', 'Ana', :at)",
          i=ids["change"], t=t, p=ids["plant"], pg=ids["page"], at=u(2026, 12, 9, 15))

    # a verified fix of JAM on the filler, done on Thursday 2026-11-26: two tickets, one still overdue
    boss = (uuid.UUID(ids["boss"]), "Erin")
    with store.tenant_session(engine, t, ids["boss"]) as s:
        fix = tickets.create(s, uuid.UUID(ids["plant"]), title="Replace jam sensor", by=boss, owner=boss, line_id=uuid.UUID(ln),
                             machine_id=uuid.UUID(m), fault_code="JAM", team="Maintenance")
        for st, kw in (("in_progress", {}), ("done", {"close_reason": "fixed"}), ("verified", {})):
            tickets.set_status(s, fix["id"], boss, st, **kw)
        other = tickets.create(s, uuid.UUID(ids["plant"]), title="Check guard interlock", by=boss, owner=boss, line_id=uuid.UUID(ln),
                       team="Controls", due_on=date(2026, 12, 3))
    with engine.begin() as c:   # the status events happen "now"; move the fix to its real day so it lands inside the review window
        c.execute(text("update ticket_event set at = :a where ticket_id = :i and kind = 'status' and text like '%→ Done'"), {"a": u(2026, 11, 26, 20), "i": fix["id"]})
        c.execute(text("update ticket_event set at = :a where ticket_id = :i and kind = 'status' and text like '%→ Verified'"), {"a": u(2026, 11, 27, 20), "i": fix["id"]})
        c.execute(text("update ticket set created_at = :a where id = :i"), {"a": u(2026, 12, 8, 15), "i": fix["id"]})
        c.execute(text("update ticket set created_at = :a where id = :i"), {"a": u(2026, 12, 1, 15), "i": other["id"]})

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "tenant_db", __import__("api.db", fromlist=["tenant_db"]).tenant_db)
    monkeypatch.setattr(routes, "_now", lambda: u(2026, 12, 14, 11, 59))        # Monday 05:59 Chicago: nothing frozen yet
    cl, who = make_client(routes.router)
    who.current = principal(tenant=t, user=ids["boss"], scopes=READ)

    # 1. live review of the week (at 05:59 Monday the page's default is still the week before: pick W50 by a day in it)
    assert cl.get(f"/lines/{ln}/weekly-review").json()["week"]["label"] == "2026-W49"
    r = cl.get(f"/lines/{ln}/weekly-review?week=2026-12-08")
    assert r.status_code == 200, r.text
    b = r.json()
    rep = b["report"]
    assert b["week"]["label"] == "2026-W50" and b["source"] == "live" and b["frozen_at"] is None
    assert rep["unplanned_minutes"] == 40 and rep["losses"]["items"][0]["key"] == "JAM"
    assert all(k["value"] is not None for k in rep["kpis"])
    assert rep["kpis"][2]["vs_last_points"] == 0 and rep["kpis"][2]["avg_weeks"] == 4          # same quality every week
    assert rep["fixes"]["count"] == 1 and rep["fixes"]["items"][0]["number"].startswith("#")
    assert rep["fixes"]["items"][0]["before_stops"] >= 1                                          # the stop of week W48 is in the 14-day baseline
    teams = {x["team"]: x for x in rep["tickets"]["teams"]}
    assert teams["Controls"]["overdue"] == 1 and teams["Controls"]["opened"] == 0 and teams["Maintenance"]["opened"] == 1 and teams["Maintenance"]["closed"] == 0
    assert [p["title"] for p in rep["projects"]["at_risk"]] == ["New infeed guard"]
    assert [c["ref"] for c in rep["book"]["changes"]] == ["BC-1"]
    assert rep["trust"]["state"] == "trusted" and rep["trust"]["coverage"]["state"] == "coming_soon"
    assert b["line_name"] == "Line 2" and b["weeks"][0]["snapshot"] is False

    # 2. the worker freezes it at Monday 06:00 plant time (not a minute before), once
    assert job.tick_all(engine, at=u(2026, 12, 14, 11, 59))["snapshots"] == 1                       # W49 (not frozen yet in this new tenant)
    with store.tenant_session(engine, t, ids["boss"]) as s:
        assert sw.get_snapshot(s, uuid.UUID(ln), MONDAY) is None                                     # W50 is not due a minute early
    assert job.tick_all(engine, at=u(2026, 12, 14, 12, 0))["snapshots"] == 1
    assert job.tick_all(engine, at=u(2026, 12, 14, 12, 15)).get("snapshots", 0) == 0               # nothing frozen twice
    with store.tenant_session(engine, t, ids["boss"]) as s:
        snap = sw.get_snapshot(s, uuid.UUID(ln), MONDAY)
        assert snap is not None and snap["report"]["unplanned_minutes"] == 40 and snap["tz"] == TZ
        assert sw.has_snapshot(s, uuid.UUID(ln), MONDAY)
        assert [w["week_start"] for w in sw.list_snapshots(s, uuid.UUID(ln))][0] == MONDAY

    # 3. another tenant sees nothing of it (RLS), not even by asking for the line
    with store.tenant_session(engine, ids["other"], ids["stranger"]) as s:
        assert sw.get_snapshot(s, uuid.UUID(ln), MONDAY) is None
        with pytest.raises(store.StoreNotFound):
            sw.list_snapshots(s, uuid.UUID(ln))
    who.current = principal(tenant=ids["other"], user=ids["stranger"], scopes=READ)
    assert cl.get(f"/lines/{ln}/weekly-review?week=2026-12-08").status_code == 404
    who.current = principal(tenant=t, user=ids["boss"], scopes=READ)

    # 4. a late import adds a stop: the meeting keeps the frozen numbers and the page lists what changed
    monkeypatch.setattr(routes, "_now", lambda: u(2026, 12, 15, 15, 0))
    with engine.begin() as c:
        late = u(2026, 12, 10, 20)
        c.execute(text("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_code, planned) "
                       "values (:t, :l, :m, 'late', :a, :b, 'E-STOP', false)"), {"t": t, "l": ln, "m": m, "a": late, "b": late + timedelta(minutes=25)})
    b = cl.get(f"/lines/{ln}/weekly-review?week=2026-12-08").json()
    assert b["source"] == "snapshot" and b["report"]["unplanned_minutes"] == 40 and b["frozen_at"] is not None
    changed = {c["key"]: c for c in b["changed"]}
    assert changed["downtime.minutes"]["was"] == 40 and changed["downtime.minutes"]["now"] == 65 and "loss.E-STOP" in changed
    assert b["weeks"][0]["snapshot"] is True
    # a snapshot is never overwritten
    with store.tenant_session(engine, t, ids["boss"]) as s:
        assert sw.save_snapshot(s, uuid.UUID(ln), week_start=MONDAY, tz=TZ, window_from=u(2026, 12, 7, 6), window_to=u(2026, 12, 14, 6),
                                report={"x": 1}, sample=False) is False
