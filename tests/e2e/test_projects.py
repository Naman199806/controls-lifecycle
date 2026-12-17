"""E2E (brief 124): an engineer creates a retrofit project linked to an improvement proposal, marks it done, and the
result is proven from the line's MES data: "improved, +3.1 OEE points" with its data window and source, then the
payback from the actual cost at the line's downtime cost. A second project without enough production days says so
instead of inventing a number; planned downtime after the change is not counted as a loss; another tenant sees none
of it. AI summaries are only saved by a person and keep their origin.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). The routes are the real
``api.routes.projects`` on a local app (the lead registers them in api.main). No LLM, no network, synthetic data.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
DONE_ON = date(2026, 11, 9)           # a Monday: 20 weekdays of production before and 20 after (28-day windows)


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.project')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0054 existed
                files = [MIGRATIONS / "0054_projects.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def plant(engine):
    """Two companies. Company A: Erin (engineer) and a Filler line with data; company B: one owner."""
    out: dict = {}
    with engine.begin() as conn:
        for key in ("a", "b"):
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                               {"n": f"Projects E2E {key} {uuid.uuid4().hex[:6]}"}).scalar_one()
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out[key] = (str(tid), str(uid))
    from store import lines, machines, plants, tenant_session
    with tenant_session(engine, out["a"][0], out["a"][1]) as s:
        p = plants.create(s, "Bottling plant")
        ln = lines.create(s, p.id, "Filler line 1")
        other = lines.create(s, p.id, "Line without data")
        capper = machines.create(s, ln.id, "Capper SC-400", downtime_cost_per_hour=Decimal("600"))
    out.update(plant=str(p.id), line=str(ln.id), empty_line=str(other.id), machine=str(capper.id))
    return out


def _seed(engine, tenant: str, line: str, day_count_good: list[tuple[date, int]], *, planned_stop_min: int = 0):
    """One 8 h shift A per day, 3 s ideal cycle (9600 parts = 100 %), good count as given."""
    with engine.begin() as conn:
        for d, good in day_count_good:
            start = datetime(d.year, d.month, d.day, 6, tzinfo=timezone.utc)
            conn.execute(text(
                "insert into production_run (tenant_id, line_id, natural_key, shift, started_at, ended_at, "
                "good_count, scrap_count, ideal_cycle_seconds, source_row) values (:t, :l, :k, 'A', :s, :e, :g, 0, "
                "3.0, 1)"), {"t": tenant, "l": line, "k": f"{line}|{d.isoformat()}", "s": start,
                             "e": start + timedelta(hours=8), "g": good})
            if planned_stop_min:
                conn.execute(text(
                    "insert into downtime_event (tenant_id, line_id, natural_key, started_at, ended_at, reason_code, "
                    "reason_text, planned, source_row) values (:t, :l, :k, :s, :e, 'CO', 'Changeover', true, 1)"),
                    {"t": tenant, "l": line, "k": f"{line}|stop|{d.isoformat()}", "s": start + timedelta(hours=1),
                     "e": start + timedelta(hours=1, minutes=planned_stop_min)})


def _weekdays(first: date, last: date) -> list[date]:
    out, d = [], first
    while d <= last:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


@pytest.fixture
def client(engine, monkeypatch):
    from v3_harness import make_client

    from api.routes import projects as routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_projects_now] = lambda: NOW
    return c, who


def test_retrofit_marked_done_is_proven_from_data_and_pays_back(engine, plant, client):
    from store import proposals, tenant_session
    from v3_harness import principal

    c, who = client
    tid, erin = plant["a"]
    who.current = principal(tenant=tid, user=erin, scopes=WRITE)
    line, machine = plant["line"], plant["machine"]
    # 28 days before DONE_ON: 70.0 % OEE (6720 good of 9600). Alternate +-100 so days are not identical.
    _seed(engine, tid, line, [(d, 6720 + (100 if i % 2 else -100))
                              for i, d in enumerate(_weekdays(date(2026, 10, 12), date(2026, 11, 6)))])
    _seed(engine, tid, line, [(d, 7018 + (100 if i % 2 else -100))
                              for i, d in enumerate(_weekdays(date(2026, 11, 9), date(2026, 12, 8)))])
    with tenant_session(engine, tid, erin) as s:
        prop = proposals.create(s, proposals.ProposalIn(
            line_id=uuid.UUID(line), machine_id=uuid.UUID(machine), loss_key="capper|jam", loss_label="Capper jams",
            loss_minutes=900, loss_events=20, loss_window_days=28, horizon="long", category="retrofit",
            title="Servo capper drive", what="Replace the cam drive with a servo.", why="Jams", inputs={},
            result={}, calculator_version="payback-1"))

    # create a retrofit project linked to the improvement, with a timeline
    made = c.post(f"/lines/{line}/projects", json={
        "title": "Servo capper retrofit", "kind": "retrofit", "owner_name": "Erin Walsh", "sponsor": "Olga Novak",
        "status": "in_progress", "start_date": "2026-09-14", "due_date": "2026-11-09", "budget": 22000,
        "kpi": "oee", "kpi_baseline": 70, "kpi_target": 73, "machine_ids": [machine]})
    assert made.status_code == 201, made.text
    pid = made.json()["id"]
    assert made.json()["status"] == "in_progress" and made.json()["result"] is None
    linked = c.post(f"/projects/{pid}/links", json={"kind": "improvement_proposal", "ref_id": str(prop.id)})
    assert linked.status_code == 201 and linked.json()["links"][0]["title"] == "Servo capper drive"
    ms = c.post(f"/projects/{pid}/milestones", json={"title": "Servo installed", "due_date": "2026-11-06"}).json()
    assert [m["title"] for m in ms["milestones"]] == ["Servo installed"]
    assert c.put(f"/project-milestones/{ms['milestones'][0]['id']}", json={"done_on": "2026-11-06"}).json()[
        "milestones"][0]["done_on"] == "2026-11-06"
    assert c.put(f"/projects/{pid}", json={"actual_cost": 20000}).json()["over_budget"] is False

    # mark it done: the result is computed from the seeded before/after data
    done = c.post(f"/projects/{pid}/status", json={"status": "done", "completed_on": DONE_ON.isoformat()})
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["status"] == "done" and body["result_headline"] == "improved, +3.1 OEE points"
    impact = body["result"]["impact"]
    assert impact["label"] == "improved" and impact["headline"] == "improved, +3.1 OEE points"
    assert (impact["before"]["production_days"], impact["after"]["production_days"]) == (20, 20)
    assert impact["before"]["start"] == "2026-10-12" and impact["after"]["end"] == "2026-12-07"
    assert impact["confidence"] == "high" and impact["target_reached"] is True
    assert impact["data_sources"] == ["MES import"]            # seeded rows have no source file name
    assert "ISO 22400" in impact["source"]
    # payback: actual cost against the dollar value of the measured change at the capper's downtime cost
    pb = body["result"]["payback"]
    assert pb["status"] == "ok" and pb["downtime_cost_per_hour"] == 600 and pb["actual_cost"] == 20000
    assert 30_000 < pb["value_per_year"] < 50_000 and 5 < pb["payback_months"] < 8
    # downtime minutes recovered: the one rule (rules.impact, brief 140), 28 days each side. Only planned
    # changeovers were logged, which are not downtime, so it says there are too few stops instead of a number.
    dt = body["result"]["downtime"]
    assert dt["status"] == "too_few_stops" and dt["recovered_minutes_per_month"] is None
    assert (dt["baseline"]["days"], dt["pilot"]["days"]) == (28, 28) and dt["pilot"]["start"] == DONE_ON.isoformat()
    assert dt["cost"]["basis"] == "plant" and dt["cost"]["cost_per_hour"] == 600
    assert [u["kind"] for u in body["updates"]][0] == "status"

    # the project shows in the line list and the plant roll-up with budget vs actual
    listed = c.get(f"/lines/{line}/projects").json()
    assert [p["title"] for p in listed["items"]] == ["Servo capper retrofit"]
    assert listed["totals"]["by_status"] == {"done": 1} and listed["totals"]["actual_cost"] == 20000
    roll = c.get(f"/plants/{plant['plant']}/projects", params={"status": "done"}).json()
    assert roll["items"][0]["line_name"] == "Filler line 1" and roll["items"][0]["kpi_target"] == 73

    # an AI-drafted summary is saved only by a person (write scope) and keeps its origin
    who.current = principal(tenant=tid, user=erin, scopes=READ)
    assert c.post(f"/projects/{pid}/updates", json={"kind": "summary", "body": "x"}).status_code == 403
    who.current = principal(tenant=tid, user=erin, scopes=WRITE)
    saved = c.post(f"/projects/{pid}/updates", json={"kind": "summary", "body": "Capper jams fell after the servo.",
                                                     "ai_drafted": True, "ai_model": "fake-model-1"})
    assert saved.status_code == 201 and saved.json()["updates"][0]["ai_drafted"] is True
    assert c.post(f"/projects/{pid}/updates", json={"kind": "note", "body": "x", "ai_drafted": True}).status_code == 422

    # another company sees nothing
    bt, bu = plant["b"]
    who.current = principal(tenant=bt, user=bu, scopes=WRITE)
    assert c.get(f"/projects/{pid}").status_code == 404
    assert c.get(f"/lines/{line}/projects").status_code == 404
    assert c.post(f"/projects/{pid}/links", json={"kind": "improvement_proposal", "ref_id": str(prop.id)}).status_code == 404


def test_done_without_enough_data_says_so_and_can_be_rechecked(engine, plant, client):
    from v3_harness import principal

    c, who = client
    tid, erin = plant["a"]
    who.current = principal(tenant=tid, user=erin, scopes=WRITE)
    line = plant["empty_line"]
    _seed(engine, tid, line, [(d, 6720) for d in _weekdays(date(2026, 11, 2), date(2026, 11, 6))])   # 5 days before
    pid = c.post(f"/lines/{line}/projects", json={"title": "Guard fixture", "kind": "quick_fix",
                                                  "owner_name": "Erin Walsh", "actual_cost": 1500}).json()["id"]
    done = c.post(f"/projects/{pid}/status", json={"status": "done", "completed_on": "2026-11-09",
                                                 "no_result_reason": "Too few production days yet"}).json()
    assert done["result"]["impact"]["label"] == "not_enough_data"
    assert done["result"]["impact"]["delta_points"] is None and "5 production days before" in done["result"]["impact"]["reason"]
    assert done["result"]["payback"]["status"] == "needs_result"
    # more production data arrives, the check runs again
    _seed(engine, tid, line, [(d, 6720 + (50 if i % 2 else -50))
                              for i, d in enumerate(_weekdays(date(2026, 10, 12), date(2026, 10, 30)))])
    _seed(engine, tid, line, [(d, 7400 + (50 if i % 2 else -50))
                              for i, d in enumerate(_weekdays(date(2026, 11, 9), date(2026, 11, 27)))])
    again = c.post(f"/projects/{pid}/result-check").json()
    assert again["result"]["impact"]["label"] == "improved"
    assert again["result"]["payback"]["status"] == "needs_downtime_cost"      # no machine has a downtime cost
    # reopening drops the old result
    reopened = c.post(f"/projects/{pid}/status", json={"status": "in_progress"}).json()
    assert reopened["result"] is None and reopened["completed_on"] is None
    assert c.post(f"/projects/{pid}/result-check").status_code == 409


def test_planned_downtime_after_the_change_is_not_a_loss(engine, plant, client):
    from v3_harness import principal

    c, who = client
    tid, erin = plant["a"]
    who.current = principal(tenant=tid, user=erin, scopes=WRITE)
    with engine.begin() as conn:
        ln = conn.execute(text("insert into line (tenant_id, plant_id, name) values (:t, :p, 'Planned stops line') "
                               "returning id"), {"t": tid, "p": plant["plant"]}).scalar_one()
    line = str(ln)
    _seed(engine, tid, line, [(d, 6720) for d in _weekdays(date(2026, 10, 12), date(2026, 11, 6))])
    # after: 60 planned minutes a day (changeover), same 70 % of the time that was planned
    _seed(engine, tid, line, [(d, 5880) for d in _weekdays(date(2026, 11, 9), date(2026, 12, 4))], planned_stop_min=60)
    pid = c.post(f"/lines/{line}/projects", json={"title": "Quick changeover kit", "kind": "improvement",
                                                  "owner_name": "Erin Walsh", "kpi": "availability"}).json()["id"]
    done = c.post(f"/projects/{pid}/status", json={"status": "done", "completed_on": DONE_ON.isoformat(),
                                                 "no_result_reason": "Planned changeovers only, no loss recovered"}).json()
    impact = done["result"]["impact"]
    assert impact["label"] == "no_change" and impact["after"]["planned_downtime_minutes"] == 1200
