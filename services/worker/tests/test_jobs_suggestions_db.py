"""run_suggestions over the real store and Postgres (RLS on), brief 154: the stop log and the PM optimiser's open
recommendation become cards, a second run refreshes instead of duplicating, the work-order fallback when a line has
no stop log, and run_all walks every tenant's lines. Set STORE_TEST_DATABASE_URL to a throwaway database. Synthetic."""
from __future__ import annotations

import importlib.util
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

URL = os.environ.get("STORE_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="STORE_TEST_DATABASE_URL not set")
ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2027, 1, 11, 5, 30, tzinfo=timezone.utc)


def _store_conftest():
    spec = importlib.util.spec_from_file_location("store_conftest", ROOT / "packages" / "store" / "tests" / "conftest.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def engine():
    import store

    c = _store_conftest()
    eng = store.make_engine(c._psycopg_url(URL))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.suggestion')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute(c.SUPABASE_SHIM)
                for f in sorted(c.MIGRATIONS.glob("0*_*.sql")):
                    raw.execute(f.read_text(encoding="utf-8"))
            else:  # an older test DB: apply what is missing
                raw.execute((c.MIGRATIONS / "0070_suggestions.sql").read_text(encoding="utf-8"))
            raw.execute(c.GRANTS)
    yield eng
    eng.dispose()


@pytest.fixture
def ts(engine):
    import store

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Suggestions Co') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return lambda: store.tenant_session(engine, tid, uid)


def _line(s, name="Bottling line 3"):
    from store import lines, machines, plants

    p = plants.create(s, f"Plant {uuid.uuid4().hex[:6]}")
    ln = lines.create(s, p.id, name)
    return ln, machines.create(s, ln.id, "Filler")


def _stop(s, ln, m, i, days_ago, code="E-101", minutes=30):
    at = NOW - timedelta(days=days_ago)
    s.conn.execute(text("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, "
                        "planned, reason_code) values (:t, :l, :m, :k, :a, :b, false, :c)"),
                   {"t": s.tenant_id, "l": ln.id, "m": m.id, "k": f"{uuid.uuid4().hex}|{i}", "a": at,
                    "b": at + timedelta(minutes=minutes), "c": code})


def test_stop_log_and_pm_recommendation_become_cards_once(ts):
    from store import pm_plans as pm
    from store import suggestions as st
    from worker import jobs_suggestions as js

    with ts() as s:
        ln, m = _line(s)
        for i, d in enumerate((6, 4, 2)):
            _stop(s, ln, m, i, d)
        pm.save_analysis(s, m.id, [pm.RecommendationIn(
            machine_id=m.id, title="Inspect valve seals", action="add", data_status="ok", rule_id="PM-R6",
            policy_version="pm-reliability-1.0", window_start=NOW - timedelta(days=90), window_end=NOW,
            fault_code="E-101", proposed_interval_days=14,
            detail={"reasons": ["3 failures that no PM task covers"],
                    "evidence": [{"kind": "failure", "ref": "work_order:w1", "label": "2027-01-05 seal leak"}]})])
    out = js.run_store_line(ts, ln.id, NOW)
    assert (out["created"], out["producers_failed"]) == (3, 0)
    with ts() as s:
        cards = {c.kind: c for c in st.list_page(s, line_id=ln.id).items}
    assert set(cards) == {"repeat_stop", "pm_change", "week_change"}
    rs = cards["repeat_stop"]
    assert rs.title == "Open a problem report: E-101 on Filler" and rs.line_name == "Bottling line 3"
    assert all(c["ref"].startswith("downtime_event:") for c in rs.citations) and len(rs.citations) == 3
    assert rs.action["href"].startswith(f"/incidents/new?machine={m.id}&code=E-101")
    pmc = cards["pm_change"]
    assert pmc.title == "Add PM on Filler: Inspect valve seals (every 14 days)"
    assert [c["ref"] for c in pmc.citations][1:] == ["work_order:w1"]
    again = js.run_store_line(ts, ln.id, NOW + timedelta(hours=2))
    assert (again["created"], again["refreshed"], again["expired"]) == (0, 3, 0)


def test_no_stop_log_uses_the_failure_work_orders(ts):
    from store import suggestions as st
    from worker import jobs_suggestions as js

    with ts() as s:
        ln, m = _line(s, "Canning line 1")
        for i, d in enumerate((20, 12, 5)):
            s.conn.execute(text("insert into work_order (id, tenant_id, machine_id, external_id, opened_at, wo_type, "
                                "downtime_minutes, source_format, failure_code, description) values (:id, :t, :m, :e, "
                                ":at, 'corrective', 40, 'maximo', 'JAM-3', 'Jam at infeed')"),
                           {"id": uuid.uuid4(), "t": s.tenant_id, "m": m.id, "e": f"WO-{i}",
                            "at": NOW - timedelta(days=d)})
    js.run_store_line(ts, ln.id, NOW)
    with ts() as s:
        got = st.list_page(s, line_id=ln.id, kind="repeat_stop").items
    assert len(got) == 1 and all(c["ref"].startswith("work_order:") for c in got[0].citations)


def test_run_all_walks_every_line(engine, ts):
    from worker import jobs_suggestions as js

    with ts() as s:
        ln, m = _line(s, "Line for run_all")
        for i, d in enumerate((3, 2, 1)):
            _stop(s, ln, m, i, d, code="E-7")
    out = js.run_all(engine, at=NOW)
    assert out.get("lines", 0) >= 1 and out.get("line_errors", 0) == 0 and out.get("created", 0) >= 1
