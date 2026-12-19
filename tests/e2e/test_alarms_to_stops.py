"""E2E (brief 282): a synthetic Ignition alarm journal (SQLite, opened read-only) -> collector alarm reader -> upload
payloads -> store -> the first-out alarm becomes a stop's suggested reason -> a person confirms -> the mapping learns.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). No network, no LLM. Synthetic data only.
Read-only toward the plant: the journal file is opened read-only and nothing is acknowledged.

1. The journal holds a jam alarm and a knock-on alarm 30 s before each of three stops (06:10, 07:10, 08:10), plus noise.
2. The collector reads it twice (a restart): the store keeps every event once.
3. Stops 1 and 2 are confirmed as "Product jam"; stop 3 is then suggested "Product jam" by the trained text map.
4. The line's alarm KPIs are computed from the stored events.
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
T0 = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)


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
        except Exception as e:
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted(MIGRATIONS.glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
        elif raw.execute("select to_regclass('public.alarm_event')").fetchone()[0] is None:
            raw.execute((MIGRATIONS / "0282_alarm_events.sql").read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def _journal(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute("create table v_alarm_journal (eventid text, eventtime text, eventtype int, label text, priority int, source text)")
    rows = []
    for n, minute in enumerate((10, 70, 130)):
        stop = T0 + timedelta(minutes=minute)
        rows += [(f"jam{n}", (stop - timedelta(seconds=30)).isoformat(), 0, f"Jam at PE1{n}", 3, "prov:filler3"),
                 (f"jam{n}", (stop + timedelta(minutes=4)).isoformat(), 1, f"Jam at PE1{n}", 3, "prov:filler3"),
                 (f"knock{n}", (stop - timedelta(seconds=5)).isoformat(), 0, "Conveyor starved", 1, "prov:filler3"),
                 (f"knock{n}", (stop + timedelta(minutes=4)).isoformat(), 1, "Conveyor starved", 1, "prov:filler3")]
    rows.append(("noise", (T0 + timedelta(minutes=30)).isoformat(), 0, "Door open", 1, "prov:filler3"))
    con.executemany("insert into v_alarm_journal values (?,?,?,?,?,?)", rows)
    con.commit()
    con.close()


def test_journal_to_suggested_reason_to_trained_map(engine, tmp_path):
    from collector.sources.alarms import ignition_journal
    from collector.sql.allowlist import AllowList
    from collector.sql.source import SqlSource, sqlite_readonly
    from store import alarm_events as ae
    from store import lines, live, machines, plants, tenant_session

    db = tmp_path / "ignition.sqlite"
    _journal(db)
    allow = AllowList.from_mapping({"alarms": {"sql": "SELECT eventid, eventtime, eventtype, label, priority, source "
                                                      "FROM v_alarm_journal WHERE eventtime > :since",
                                               "params": ["since"], "entity": "alarms"}})
    reader = ignition_journal(SqlSource(lambda: sqlite_readonly(db), allow, dialect="sqlite"), "alarms")
    events = asyncio.run(reader.read_since())
    assert len(events) == 13                       # 3 stops x (2 alarms x raise + clear) + 1 noise raise

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Alarm e2e') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": tid, "u": uid})
    with tenant_session(engine, tid, uid) as s:
        ln = lines.create(s, plants.create(s, "Akron bottling").id, "Filler line 1")
        m = machines.create(s, ln.id, "Filler 3")
        payload = [ae.AlarmEventIn(event_id=e.event_id, source=e.source, key=e.key, kind=e.kind, ts=e.ts, text=e.text,
                                   severity=e.severity, area=e.area) for e in events]
        first = ae.save_events(s, m.id, payload)
        again = ae.save_events(s, m.id, payload)                  # the collector re-reads after a restart
        assert first.saved == len(events) and again.saved == 0 and again.duplicates == len(events)

        stops = []
        for minute in (10, 70, 130):
            ts = T0 + timedelta(minutes=minute)
            live.save_events(s, "opcua", m.id, [live.StateEventIn(state="running", ts=ts - timedelta(minutes=5)),
                                                 live.StateEventIn(state="faulted", ts=ts),
                                                 live.StateEventIn(state="running", ts=ts + timedelta(minutes=4))])
            stops.append(s.conn.execute(text("select id from downtime_event where machine_id = :m and started_at = :t"),
                                        {"m": m.id, "t": ts}).scalar_one())

        for stop in stops[:2]:
            sug = ae.suggest_for_stop(s, stop)
            assert sug.alarm_text.startswith("Jam at PE1")            # first out, not the knock-on "Conveyor starved"
            assert sug.suggested_reason_id is None
            ae.decide(s, stop, "changed", reason_id="jam", reason_label="Product jam", user_id=uid)
        third = ae.suggest_for_stop(s, stops[2])
        assert (third.suggested_reason_id, third.suggested_reason_label) == ("jam", "Product jam")

        k = ae.kpis(s, m.id, T0, T0 + timedelta(hours=3))
        assert k.activations == 7 and k.rate_band in ("acceptable", "manageable")
        assert k.flood_periods == () and k.standing == ()
