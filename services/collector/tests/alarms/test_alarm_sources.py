"""Alarm sources against synthetic journals: Ignition, FactoryTalk, WinCC (SQLite read-only), CSV, OPC UA A&C."""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timezone

import pytest

from collector.errors import CollectorConfigError
from collector.sources.alarms import (
    AlarmSpec, CsvAlarmSource, OpcuaAlarmSource, SqlAlarmSource, factorytalk_events, ignition_journal,
    rows_to_events, wincc_alarm_log,
)
from collector.sql.allowlist import AllowList
from collector.sql.source import SqlSource, sqlite_readonly

UTC = timezone.utc
T = lambda h, m, s=0: datetime(2026, 12, 1, h, m, s, tzinfo=UTC)  # noqa: E731


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


def sql_source(db, query_sql):
    allow = AllowList.from_mapping({"alarms": {"sql": query_sql, "params": ["since"], "entity": "alarms"}})
    return SqlSource(lambda: sqlite_readonly(db), allow, dialect="sqlite")


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "hmi.sqlite"
    con = sqlite3.connect(p)
    con.executescript("""
      create table v_ignition (eventid text, eventtime text, eventtype int, label text, priority int, source text);
      insert into v_ignition values
        ('e1','2026-12-01T06:00:00+00:00',0,'Guard door open',3,'prov:filler3/door'),
        ('e1','2026-12-01T06:00:20+00:00',2,'Guard door open',3,'prov:filler3/door'),
        ('e1','2026-12-01T06:05:00+00:00',1,'Guard door open',3,'prov:filler3/door'),
        ('e2','2026-12-01T06:10:00+00:00',0,'Low air pressure',2,'prov:filler3/air');
      create table v_ft (eventtime text, alarmname text, condition text, message text, severity int, area text);
      insert into v_ft values
        ('2026-12-01T07:00:00+00:00','Jam_PE12','Active','Jam at PE12',800,'Filler3'),
        ('2026-12-01T07:00:30+00:00','Jam_PE12','Acknowledged','Jam at PE12',800,'Filler3'),
        ('2026-12-01T07:03:00+00:00','Jam_PE12','Return to Normal','Jam at PE12',800,'Filler3'),
        ('2026-12-01T07:04:00+00:00','Jam_PE12','Weird state','Jam at PE12',800,'Filler3');
      create table v_wincc (datetime text, msgnr int, state int, text1 text, class int, text2 text);
      insert into v_wincc values
        ('2026-12-01T08:00:00+00:00',1001,1,'Motor overload',1,'Conv2'),
        ('2026-12-01T08:02:00+00:00',1001,2,'Motor overload',1,'Conv2'),
        ('2026-12-01T08:01:00+00:00',1001,4,'Motor overload',1,'Conv2');
    """)
    con.commit()
    con.close()
    return p


def kinds(events):
    return [(e.key, e.kind, e.ts.minute) for e in events]


def test_ignition_journal_groups_by_event_id(db):
    q = "SELECT eventid, eventtime, eventtype, label, priority, source FROM v_ignition WHERE eventtime > :since"
    src = ignition_journal(sql_source(db, q), "alarms")
    run(src.connect())
    ev = run(src.read_since())
    assert kinds(ev) == [("e1", "raised", 0), ("e1", "acked", 0), ("e1", "cleared", 5), ("e2", "raised", 10)]
    assert ev[0].text == "Guard door open" and ev[0].severity == 3 and ev[0].area == "prov:filler3/door"
    assert all(e.source == "ignition" and e.ts.tzinfo for e in ev)


def test_since_filters_and_event_ids_are_stable(db):
    q = "SELECT eventid, eventtime, eventtype, label, priority, source FROM v_ignition WHERE eventtime > :since"
    src = ignition_journal(sql_source(db, q), "alarms")
    first = run(src.read_since())
    again = run(src.read_since())
    assert [e.event_id for e in first] == [e.event_id for e in again]
    assert len({e.event_id for e in first}) == len(first)
    late = run(src.read_since(T(6, 8)))                # 5 minute overlap: reads from 6:03
    assert kinds(late) == [("e1", "cleared", 5), ("e2", "raised", 10)]


def test_factorytalk_maps_states_and_counts_unknown(db):
    q = "SELECT eventtime, alarmname, condition, message, severity, area FROM v_ft WHERE eventtime > :since"
    src = factorytalk_events(sql_source(db, q), "alarms")
    ev = run(src.read_since())
    assert kinds(ev) == [("Jam_PE12", "raised", 0), ("Jam_PE12", "acked", 0), ("Jam_PE12", "cleared", 3)]
    assert src.skipped == 1


def test_wincc_state_codes_and_sorting(db):
    q = "SELECT datetime, msgnr, state, text1, class, text2 FROM v_wincc WHERE datetime > :since"
    ev = run(wincc_alarm_log(sql_source(db, q), "alarms").read_since())
    assert kinds(ev) == [("1001", "raised", 0), ("1001", "acked", 1), ("1001", "cleared", 2)]


def test_a_write_query_is_refused_before_it_runs(db):
    from collector.sql.errors import SqlNotSelectError
    with pytest.raises(SqlNotSelectError):
        AllowList.from_mapping({"alarms": {"sql": "DELETE FROM v_ignition WHERE eventtime > :since", "params": ["since"]}})


GENERIC = AlarmSpec(source="csv", key="id", ts="time", state="event", text="alarm text",
                    state_map={"IN": "raised", "ACK": "acked", "OUT": "cleared"})


def test_csv_events_semicolon_and_cp1252(tmp_path):
    f = tmp_path / "alarms.csv"
    f.write_bytes("id;time;event;alarm text\nA1;2026-12-01T09:00:00Z;IN;Überlast Motor\nA1;2026-12-01T09:04:00Z;OUT;Überlast Motor\n"
                  .encode("cp1252"))
    src = CsvAlarmSource(f, GENERIC)
    run(src.connect())
    ev = run(src.read_since())
    assert kinds(ev) == [("A1", "raised", 0), ("A1", "cleared", 4)]
    assert ev[0].text == "Überlast Motor"


def test_csv_occurrence_rows(tmp_path):
    f = tmp_path / "occ.csv"
    f.write_text("Alarm,Time In,Time Ack,Time Out\nJam,2026-12-01T10:00:00Z,2026-12-01T10:01:00Z,\n", encoding="utf-8-sig")
    spec = AlarmSpec(source="csv", key="id", text="alarm", raised="time in", acked="time ack", cleared="time out")
    ev = run(CsvAlarmSource(f, spec).read_since())
    assert [(e.kind, e.ts.minute) for e in ev] == [("raised", 0), ("acked", 1)]
    assert ev[0].text == "Jam" and ev[0].key.startswith("Jam@")


def test_csv_bad_columns_fail_loudly_and_missing_file(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("a,b\n1,2\n")
    with pytest.raises(CollectorConfigError, match="no time column"):
        run(CsvAlarmSource(f, GENERIC).read_since())
    with pytest.raises(CollectorConfigError, match="not found"):
        run(CsvAlarmSource(tmp_path / "nope.csv", GENERIC).connect())


def test_spec_needs_a_state_map():
    with pytest.raises(CollectorConfigError):
        AlarmSpec(source="x")
    with pytest.raises(CollectorConfigError):
        AlarmSpec(source="x", state_map={"1": "deleted"})


def test_rows_without_time_or_key_are_skipped():
    spec = AlarmSpec(source="x", key="k", ts="t", state="s", text="x", state_map={"1": "raised"})
    ev = rows_to_events(["k", "t", "s", "x"], [("a", None, 1, ""), ("", "2026-12-01T00:00:00Z", 1, ""),
                                               ("b", "2026-12-01T00:00:00Z", 1, "txt")], spec)
    assert [e.key for e in ev] == ["b"]


class Feed:
    def __init__(self, can_write=False):
        self._w, self.cb = can_write, None

    async def can_write(self):
        return self._w

    async def subscribe_events(self, interval_ms, callback):
        self.cb = callback


def test_opcua_ac_emits_only_state_changes():
    src, feed = OpcuaAlarmSource(area="Filler3"), Feed()
    run(src.start(feed))
    send = feed.cb
    base = {"ConditionName": "HighTemp", "Message": "Temp high", "Severity": 700}
    send({**base, "ActiveState": True, "AckedState": False, "Time": T(11, 0)})
    send({**base, "ActiveState": True, "AckedState": False, "Time": T(11, 0, 5)})        # repeat: nothing new
    send({**base, "ActiveState": True, "AckedState": True, "Time": T(11, 1)})
    send({**base, "ActiveState": False, "AckedState": True, "Time": T(11, 3)})
    send({**base, "ActiveState": True, "AckedState": False, "Time": T(11, 9)})           # re-activation
    send({**base, "ActiveState": True, "AckedState": True, "Time": T(11, 10)})           # needs its own ack
    send({"Message": "no state"})
    ev = src.drain()
    assert [(e.kind, e.ts.minute) for e in ev] == [("raised", 0), ("acked", 1), ("cleared", 3), ("raised", 9), ("acked", 10)]
    assert ev[0].text == "Temp high" and ev[0].severity == 700 and ev[0].area == "Filler3"
    assert src.ignored == 1 and src.drain() == []


def test_opcua_ac_refuses_a_session_that_could_write():
    with pytest.raises(CollectorConfigError, match="read-only"):
        run(OpcuaAlarmSource().start(Feed(can_write=True)))
