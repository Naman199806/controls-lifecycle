"""store.alarm_events against a real Postgres with RLS (brief 282). Skipped when no database is available.

Events are stored once, folded into occurrences and ISA-18.2 numbers; a stop gets the first-out alarm as its suggested
reason, and confirmed or changed pairs train the text map by the fixed rule (two confirmations, clear majority).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from store import lines, live, machines, plants
from store import alarm_events as ae
from store.errors import StoreInvalidInput, StoreNotFound

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
at = lambda m, s=0: T0 + timedelta(minutes=m, seconds=s)  # noqa: E731


def machine(s):
    tag = uuid.uuid4().hex[:6]
    return machines.create(s, lines.create(s, plants.create(s, f"Alarm plant {tag}").id, "Line 1").id, f"Filler {tag}")


def ev(key, kind, ts, text="", sev=None):
    return ae.AlarmEventIn(event_id=f"{key}-{kind}-{ts.isoformat()}"[:64].ljust(8, "x"), source="ignition", key=key,
                           kind=kind, ts=ts, text=text or key, severity=sev)


def stop_at(s, m, ts):
    live.save_events(s, "opcua", m.id, [live.StateEventIn(state="running", ts=ts - timedelta(hours=1)),
                                         live.StateEventIn(state="faulted", ts=ts)])
    from sqlalchemy import text
    return s.conn.execute(text("select id from downtime_event where machine_id = :m and started_at = :t"),
                          {"m": m.id, "t": ts}).scalar_one()


def test_events_are_stored_once_and_validated(a):
    with a() as s:
        m = machine(s)
        batch = [ev("jam", "raised", at(1)), ev("jam", "cleared", at(3))]
        assert ae.save_events(s, m.id, batch) == ae.SaveResult(2, 2, 0)
        assert ae.save_events(s, m.id, batch + [ev("x", "raised", at(5))]) == ae.SaveResult(3, 1, 2)
        with pytest.raises(StoreInvalidInput):
            ae.save_events(s, m.id, [ae.AlarmEventIn("abcdefgh", "ignition", "k", "deleted", at(1))])
        with pytest.raises(StoreInvalidInput):
            ae.save_events(s, m.id, [ae.AlarmEventIn("abcdefgh", "plc", "k", "raised", at(1))])
        with pytest.raises(StoreInvalidInput):
            ae.save_events(s, m.id, [ae.AlarmEventIn("abcdefgh", "csv", "k", "raised", datetime(2026, 1, 1))])
        with pytest.raises(StoreNotFound):
            ae.save_events(s, uuid.uuid4(), batch)


def test_kpis_from_stored_events(a):
    with a() as s:
        m = machine(s)
        ae.save_events(s, m.id, [ev(f"a{i}", "raised", at(10, i * 10)) for i in range(12)]
                       + [ev("a0", "cleared", at(12))])
        k = ae.kpis(s, m.id, T0, T0 + timedelta(hours=1))
        assert k.activations == 12 and len(k.flood_periods) == 1
        with pytest.raises(StoreInvalidInput):
            ae.kpis(s, m.id, T0, T0 + timedelta(days=40))


def test_suggestion_is_the_first_out_alarm_and_trains_by_fixed_rules(a):
    with a() as s:
        m = machine(s)

        def run_stop(minute, text, decision=None, reason=("jam", "Product jam")):
            ts = at(minute)
            ae.save_events(s, m.id, [ev(f"c{minute}", "raised", ts - timedelta(seconds=40), text, 2),
                                     ev(f"d{minute}", "raised", ts - timedelta(seconds=5), "Conveyor stopped", 1)])
            stop = stop_at(s, m, ts)
            sug = ae.suggest_for_stop(s, stop)
            assert sug.alarm_text == text and sug.state == "pending"
            assert ae.suggest_for_stop(s, stop) == sug                       # stored once
            if decision:
                ae.decide(s, stop, decision, reason_id=reason[0], reason_label=reason[1])
            return sug

        first = run_stop(100, "Jam at PE12")
        assert first.suggested_reason_id is None                              # nothing trained yet
        run_stop(200, "Jam at PE12", "changed")
        assert run_stop(300, "Jam at PE12", "changed").suggested_reason_id is None   # one confirmation so far
        s2 = run_stop(400, "Jam at PE12")                                     # two confirmations: now suggested
        assert (s2.suggested_reason_id, s2.suggested_reason_label) == ("jam", "Product jam")
        s3 = run_stop(500, "Jam at PE13")                                     # numbers masked: learns from PE12
        assert s3.suggested_reason_id == "jam"
        stop = stop_at(s, m, at(500) + timedelta(hours=3))
        assert ae.suggest_for_stop(s, stop) is None                           # no alarm near this stop


def test_decide_rules(a):
    with a() as s:
        m = machine(s)
        ae.save_events(s, m.id, [ev("x", "raised", at(99, 30), "Odd alarm")])
        stop = stop_at(s, m, at(100))
        with pytest.raises(StoreNotFound):
            ae.decide(s, stop, "dismissed")
        ae.suggest_for_stop(s, stop)
        with pytest.raises(StoreInvalidInput):
            ae.decide(s, stop, "confirmed")                                  # nothing suggested to confirm
        with pytest.raises(StoreInvalidInput):
            ae.decide(s, stop, "changed")                                    # needs a reason
        with pytest.raises(StoreInvalidInput):
            ae.decide(s, stop, "approved")
        assert ae.decide(s, stop, "dismissed").state == "dismissed"
        with pytest.raises(StoreInvalidInput):
            ae.decide(s, stop, "dismissed")                                  # decided once


def test_rls_other_tenant_sees_nothing(a, b):
    with a() as s:
        m = machine(s)
        ae.save_events(s, m.id, [ev("k", "raised", at(1))])
        mid = m.id
    with b() as s:
        with pytest.raises(StoreNotFound):
            ae.occurrences(s, mid, T0, T0 + timedelta(hours=1))
        from sqlalchemy import text
        assert s.conn.execute(text("select count(*) from alarm_event")).scalar_one() == 0
