"""store.live_watch against a real Postgres with RLS (brief 91 watch-list contract). Skipped without a database."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, live, live_watch, machines, plants
from store.errors import StoreInvalidInput, StoreNotFound


def machine(s):
    p = plants.create(s, f"Watch plant {uuid.uuid4().hex[:6]}")
    return machines.create(s, lines.create(s, p.id, "Line 1").id, "Filler")


def test_add_list_and_extend(a):
    with a() as s:
        m = machine(s)
        got = live_watch.add(s, m.id, ["Filler.Motor.Fault", "Filler.Speed", "Filler.Speed"], "fault_trace",
                             ttl_minutes=30)
        assert [w.tag for w in got] == ["Filler.Motor.Fault", "Filler.Speed"]
        assert all(w.reason == "fault_trace" and w.expires_at is not None and w.requested_by == s.user_id
                   for w in got)
        first_expiry = got[0].expires_at
        # a permanent request for the same tag wins over the expiry; the first reason is kept
        again = live_watch.add(s, m.id, ["Filler.Motor.Fault"], "manual")
        assert again[0].expires_at is None and again[0].reason == "fault_trace"
        # a shorter expiry never shortens a longer one
        shorter = live_watch.add(s, m.id, ["Filler.Speed"], "hmi", ttl_minutes=1)
        assert shorter[0].expires_at == first_expiry
        assert [w.tag for w in live_watch.list(s, m.id)] == ["Filler.Motor.Fault", "Filler.Speed"]
        assert live_watch.remove(s, m.id, "Filler.Speed") is True
        assert live_watch.remove(s, m.id, "Filler.Speed") is False
        assert [w.tag for w in live_watch.list(s, m.id)] == ["Filler.Motor.Fault"]


def test_expired_rows_are_hidden_and_replaced(a):
    with a() as s:
        m = machine(s)
        live_watch.add(s, m.id, ["T1"], "hmi", ttl_minutes=5)
        s.conn.execute(text("update live_watch_tag set expires_at = now() - interval '1 minute' where tag = 'T1'"))
        assert live_watch.list(s, m.id) == []
        got = live_watch.add(s, m.id, ["T1"], "manual", ttl_minutes=10)
        assert got[0].reason == "manual" and got[0].expires_at > datetime.now(timezone.utc)


def test_validation(a):
    with a() as s:
        m = machine(s)
        for bad in ([], [""], ["x" * 201]):
            with pytest.raises(StoreInvalidInput):
                live_watch.add(s, m.id, bad, "manual")
        with pytest.raises(StoreInvalidInput):
            live_watch.add(s, m.id, ["T"], "because")
        with pytest.raises(StoreInvalidInput):
            live_watch.add(s, m.id, ["T"], "manual", ttl_minutes=0)
        with pytest.raises(StoreInvalidInput):
            live_watch.add(s, m.id, [f"T{i}" for i in range(live_watch.MAX_TAGS_PER_CALL + 1)], "manual")
        with pytest.raises(StoreNotFound):
            live_watch.add(s, uuid.uuid4(), ["T"], "manual")


def test_latest_values_come_from_collector_samples(a):
    with a() as s:
        m = machine(s)
        live_watch.add(s, m.id, ["Filler.Speed", "Never.Seen"], "fault_trace")
        t0 = datetime(2026, 12, 8, 6, 0, tzinfo=timezone.utc)
        live.save_samples(s, "opcua", m.id, [live.SampleIn("Filler.Speed", t0, 120.0, "bpm"),
                                              live.SampleIn("Filler.Speed", t0 + timedelta(seconds=5), 118.0, "bpm")])
        got = live_watch.latest_values(s, m.id, [w.tag for w in live_watch.list(s, m.id)])
        assert set(got) == {"Filler.Speed"}
        assert got["Filler.Speed"].value == 118.0 and got["Filler.Speed"].unit == "bpm"
        assert got["Filler.Speed"].ts == t0 + timedelta(seconds=5)


def test_rls_keeps_tenants_apart(a, b):
    with a() as s:
        m = machine(s)
        live_watch.add(s, m.id, ["Secret.Tag"], "manual")
    with b() as s:
        assert live_watch.list(s, m.id) == []
        with pytest.raises(StoreNotFound):
            live_watch.add(s, m.id, ["Other"], "manual")
        assert live_watch.remove(s, m.id, "Secret.Tag") is False
    with a() as s:
        assert [w.tag for w in live_watch.list(s, m.id)] == ["Secret.Tag"]


def test_table_has_rls(engine):
    with engine.begin() as conn:
        for table in ("live_watch_tag", "alarm_map", "hmi_view_token", "hmi_setting"):
            assert conn.execute(text("select relrowsecurity from pg_class where relname = :t"),
                                {"t": table}).scalar_one() is True
