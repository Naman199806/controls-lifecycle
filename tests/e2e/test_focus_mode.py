"""E2E (brief 141): a new company starts a pilot on one line and sees only that problem. Focus is on by default, Home
leads with downtime minutes this week against the baseline week (from the plant's own CMMS work orders), MTTR and
repeat stops, then the open stops and what to fix first; an admin turns focus off for everyone and back to the default;
a member cannot; another company never sees any of it.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). No network, no LLM. The routers are
mounted on a local app (api.main is lead-owned; see PR notes). Focus changes the menu only: another line's numbers
still answer while focus is on, and Home's numbers still answer with focus off. The web tests
(apps/web/features/focus/items.test.ts) check that every page route still has a place in the focus sidebar.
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
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SCOPES = frozenset({"plant:read", "plant:write"})
TODAY = date(2026, 12, 15)
PILOT_START = date(2026, 12, 1)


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
        if raw.execute("select to_regclass('public.tenant_focus')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:  # a database another suite migrated before 0064 existed
                files = [MIGRATIONS / "0064_focus_mode.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def make_company(engine, name: str) -> tuple[str, dict[str, str]]:
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"{name} {uuid.uuid4().hex[:6]}"}).scalar_one()
        users = {}
        for role in ("owner", "member"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": uid, "r": role})
            users[role] = str(uid)
    return str(tid), users


def at(day: date, hour: int = 8) -> datetime:
    return datetime.combine(day, datetime.min.time(), timezone.utc) + timedelta(hours=hour)


# The plant's CMMS history for the pilot line (synthetic): November is the baseline, December the pilot.
HISTORY = [
    # (machine, day, failure code, downtime minutes, repair minutes, type)
    ("Filler", date(2026, 11, 2), "F004", 90, 80, "corrective"),
    ("Filler", date(2026, 11, 9), "F004", 120, 110, "corrective"),       # repeats Nov 2 (7 days)
    ("Filler", date(2026, 11, 20), "F004", 60, 50, "corrective"),        # repeats Nov 9 (11 days)
    ("Capper", date(2026, 11, 5), "E21", 45, 40, "corrective"),
    ("Capper", date(2026, 11, 26), "E21", 30, 30, "corrective"),         # 21 days later: not a repeat
    ("Labeler", date(2026, 11, 14), "J1", 75, 70, "corrective"),
    ("Labeler", date(2026, 11, 15), None, 0, 30, "preventive"),          # PM: not a stop
    ("Filler", date(2026, 12, 3), "F004", 40, 35, "corrective"),
    ("Filler", date(2026, 12, 10), "F004", 25, 20, "corrective"),        # this week, repeats Dec 3
    ("Capper", date(2026, 12, 13), "E21", 15, 10, "corrective"),         # this week
]


def seed(engine, tid, owner):
    from store import incidents, lines, machines, plans, plants, tenant_session
    with tenant_session(engine, tid, owner) as s:
        p = plants.create(s, "Akron bottling")
        line = lines.create(s, p.id, "Bottling line 2")
        other = lines.create(s, p.id, "Canning line 1")
        ms = {n: machines.create(s, line.id, n) for n in ("Filler", "Capper", "Labeler")}
        plans.create_plan(s, plant_id=p.id, line_id=line.id, kind="pilot", lines=1, start_date=PILOT_START,
                          end_date=PILOT_START + timedelta(days=29), amount=0, currency="USD", calculator_version="e2e")
        for i, (m, day, code, down, fix, kind) in enumerate(HISTORY):
            s.conn.execute(text(
                "insert into work_order (id, tenant_id, machine_id, external_id, opened_at, closed_at, failure_code, "
                "description, downtime_minutes, wo_type, match_status) values (:id, :t, :m, :x, :o, :c, :f, :d, :dm, "
                ":k, 'matched')"),
                {"id": uuid.uuid4(), "t": tid, "m": ms[m].id, "x": f"WO-{1000 + i}", "o": at(day),
                 "c": at(day) + timedelta(minutes=fix), "f": code, "d": f"{m} stopped", "dm": down, "k": kind})
        incidents.create(s, incidents.IncidentIn(title="Filler stopped: F004 drive fault", machine_id=ms["Filler"].id,
                                                 severity=1, fault_code="F004"))
    return line, other


def test_pilot_focus_end_to_end(engine, monkeypatch):
    import api.db
    from api.routes import focus as focus_routes
    from v3_harness import make_client, principal

    monkeypatch.setattr(api.db, "get_engine", lambda: engine)
    c, who = make_client(focus_routes.router)
    c.app.dependency_overrides[focus_routes.get_focus_today] = lambda: TODAY

    tid, users = make_company(engine, "Pilot plant")
    owner = principal(tenant=tid, user=users["owner"], scopes=SCOPES)
    member = principal(tenant=tid, user=users["member"], scopes=SCOPES)

    # before the pilot: the usual sidebar
    who.current = member
    assert c.get("/focus").json()["enabled"] is False

    # the company starts a pilot on one line: focus is on by default, for every member
    line, other = seed(engine, tid, users["owner"])
    s = c.get("/focus").json()
    assert (s["enabled"], s["source"], s["pilot_line_id"], s["can_edit"]) == (True, "pilot", str(line.id), False)
    assert "turn focus off" in s["why"]

    # Home leads with the one number for the pilot line
    home = c.get("/focus/home").json()
    assert home["line_name"] == "Bottling line 2"
    assert (home["baseline"]["since"], home["baseline"]["until"]) == ("2026-11-01", "2026-11-30")
    assert (home["baseline"]["stops"], home["week"]["stops"]) == (6, 2)
    n = {x["key"]: x for x in home["numbers"]}
    # downtime: this week 25 + 15 = 40; baseline 420 minutes over 30 days = 98 a week
    assert (n["downtime_minutes"]["this_week"], n["downtime_minutes"]["baseline_week"]) == (40.0, 98.0)
    assert n["downtime_minutes"]["better"] is True and n["downtime_minutes"]["change"] == -58.0
    # time to repair is downtime / stops, as on every screen (brief 357): 40 / 2 = 20; 420 / 6 = 70
    assert (n["mttr_minutes"]["this_week"], n["mttr_minutes"]["baseline_week"]) == (20.0, 70.0)
    # repeats: this week 1 (Dec 10 after Dec 3); baseline 2 (Nov 9, Nov 20) scaled to a week
    assert (n["repeat_stops"]["this_week"], n["repeat_stops"]["baseline_week"]) == (1.0, round(2 * 7 / 30, 1))
    assert [x["title"] for x in home["open_stops"]] == ["Filler stopped: F004 drive fault"]
    # what to fix first (last 30 days): Filler F004 (40 + 25 + 60 = 125 min, Nov 20 is inside), then Capper E21
    assert [(f["machine"], f["fault"], f["downtime_minutes"]) for f in home["fix_first"]][:2] == [
        ("Filler", "F004", 125), ("Capper", "E21", 45)]
    assert all(e.startswith("work_order:") for f in home["fix_first"] for e in f["evidence"])
    assert "compare with care" in home["notes"][0]          # 6 baseline stops: fewer than 10

    # another line of the same company still opens (focus hides nothing)
    other_home = c.get("/focus/home", params={"line_id": str(other.id)}).json()
    assert other_home["line_name"] == "Canning line 1" and other_home["week"]["stops"] == 0

    # a member cannot switch it; the owner turns it off for everyone, then back to the default
    assert c.put("/focus", json={"enabled": False}).status_code == 403
    who.current = owner
    assert c.put("/focus", json={"enabled": False}).json()["source"] == "admin"
    who.current = member
    assert c.get("/focus").json()["enabled"] is False
    assert c.get("/focus/home").status_code == 200           # Home's numbers still answer with focus off
    who.current = owner
    assert c.delete("/focus").json()["enabled"] is True

    # another company sees none of it
    tid2, users2 = make_company(engine, "Other plant")
    who.current = principal(tenant=tid2, user=users2["owner"], scopes=SCOPES)
    assert c.get("/focus").json()["source"] == "default"
    assert c.get("/focus/home", params={"line_id": str(line.id)}).status_code == 404
