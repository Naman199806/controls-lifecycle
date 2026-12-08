"""Read-only SQL and MES SQL-view sources against a synthetic SQLite file opened read-only."""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timezone

import pytest

from collector.sql.allowlist import AllowList
from collector.sql.errors import SqlNotSelectError
from collector.sql.source import SqlSource, sqlite_readonly
from collector.sources import MesSqlSource, SqlSignalSource

UTC = timezone.utc


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


@pytest.fixture
def db(tmp_path):
    p = tmp_path / "mes.sqlite"
    con = sqlite3.connect(p)
    con.executescript("""
        create table signal_log (tag text, ts text, val text);
        insert into signal_log values ('Filler3.State', '2026-12-01T06:00:00+00:00', '1'),
                                      ('Filler3.Good',  '2026-12-01T06:00:00+00:00', '1000'),
                                      ('Filler3.State', '2026-12-01T06:30:00+00:00', '3'),
                                      ('Filler3.Good',  '2026-12-01T06:30:00+00:00', '1500');
        create table v_line_status (ts text, Filler3_State integer, Filler3_Good integer);
        insert into v_line_status values ('2026-12-01T06:00:00+00:00', 1, 1000), ('2026-12-01T06:30:00+00:00', 3, 1500);
    """)
    con.commit()
    con.close()
    return p


def source(db, sql, cls=SqlSignalSource, **kw):
    allow = AllowList.from_mapping({"signals": {"sql": sql, "params": ["since"], "entity": "signals"}})
    return cls(SqlSource(lambda: sqlite_readonly(db), allow, dialect="sqlite"), "signals", **kw)


LONG = "SELECT tag AS address, ts, val AS value FROM signal_log WHERE ts > :since ORDER BY ts"


def test_long_shape_browse_read_and_poll(db):
    src = source(db, LONG)
    run(src.connect())
    assert [n.address for n in run(src.browse())] == ["Filler3.Good", "Filler3.State"]
    (st,) = run(src.read(["Filler3.State"]))
    assert st.value == "3" and st.ts == datetime(2026, 12, 1, 6, 30, tzinfo=UTC)
    new = run(src._changes(["Filler3.State"], {"Filler3.State": datetime(2026, 12, 1, 6, 0, tzinfo=UTC)}))
    assert [(v.address, v.value) for v in new] == [("Filler3.State", "3")]


def test_wide_shape_mes_view(db):
    src = source(db, "SELECT ts, Filler3_State, Filler3_Good FROM v_line_status WHERE ts > :since", MesSqlSource,
                 shape="wide")
    assert src.kind == "mes_sql"
    assert [n.address for n in run(src.browse())] == ["Filler3_Good", "Filler3_State"]
    assert [v.value for v in run(src.read(["Filler3_Good", "Filler3_State"]))] == [1500, 3]


def test_only_allow_listed_selects_and_the_file_stays_read_only(db):
    with pytest.raises(SqlNotSelectError):
        source(db, "UPDATE signal_log SET val = '0' WHERE ts > :since")
    con = sqlite_readonly(db)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("insert into signal_log values ('x', 'y', 'z')")


def test_missing_columns_are_reported(db):
    src = source(db, "SELECT tag, ts FROM signal_log WHERE ts > :since")
    with pytest.raises(ValueError, match="columns"):
        run(src.connect())
