"""Read-only SQL source (brief 105): SELECT-only, allow-listed queries, no writes. SQLite stands in for
SQL Server / Postgres / MySQL; every table and row here is synthetic."""
from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

import pytest

from collector.sql import (
    AllowList, AllowedQuery, SqlLimitError, SqlNotAllowedError, SqlNotSelectError, SqlSource, assert_select_only,
    export_csv, sqlite_readonly,
)


@pytest.fixture()
def db(tmp_path: Path) -> Path:
    path = tmp_path / "plant.db"
    con = sqlite3.connect(path)
    con.executescript("""
        create table assets (asset_id text, name text, maker text, line text);
        insert into assets values ('FL1-FILL', 'Filler PLC cell', 'Allen-Bradley', 'Filler line 1'),
                                  ('FL1-CAP', 'Capper press', 'Bosch', 'Filler line 1'),
                                  ('PK2-WRAP', 'Shrink wrapper', 'Lantech', 'Pack line 2');
        create table downtime (machine text, line text, start_time text, end_time text, reason text);
        insert into downtime values ('Filler PLC cell', 'Filler line 1', '2026-11-30 06:40', '2026-11-30 07:05', 'Jam');
    """)
    con.commit()
    con.close()
    return path


ALLOW = {
    "assets_line1": {"sql": "SELECT asset_id AS \"Asset ID\", name AS \"Asset Name\", maker AS Make, line AS Location "
                            "FROM assets WHERE line = :line ORDER BY asset_id",
                     "entity": "assets", "params": ["line"]},
    "downtime": {"sql": "with d as (select * from downtime) select machine as Machine, line as Line, "
                        "start_time as \"Start Time\", end_time as \"End Time\", reason as Reason from d",
                 "entity": "downtime"},
}


def source(db: Path, **kw) -> SqlSource:
    return SqlSource(lambda: sqlite_readonly(db), AllowList.from_mapping(ALLOW), dialect="sqlite", **kw)


# ---- guard ---------------------------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "SELECT 1",
    "select * from assets",
    "  -- leading comment\n select name from assets",
    "WITH x AS (SELECT 1 AS a) SELECT a FROM x",
    "select 'drop table assets; delete' as s",          # keywords inside a string are data
    "select \"update\" from t",                            # a quoted identifier named update
    "select 1;",                                           # one trailing semicolon
])
def test_select_only_accepts(sql):
    assert assert_select_only(sql)


@pytest.mark.parametrize("sql", [
    "INSERT INTO assets VALUES ('x','y','z','w')",
    "update assets set name = 'x'",
    "DELETE FROM assets",
    "drop table assets",
    "select 1; drop table assets",
    "select 1; select 2",
    "/* hi */ delete from assets",
    "select * into backup from assets",
    "with d as (delete from assets returning *) select * from d",
    "exec sp_who",
    "EXECUTE ('select 1')",
    "merge into assets using x on 1=1 when matched then delete",
    "truncate table assets",
    "attach database 'x.db' as x",
    "pragma writable_schema = 1",
    "select * from assets for update",
    "create table t (a int)",
    "alter table assets add column z int",
    "grant select on assets to public",
    "",
    "   ",
    "explain select 1",
    "select load_extension('evil')",
])
def test_select_only_rejects(sql):
    with pytest.raises(SqlNotSelectError) as e:
        assert_select_only(sql)
    assert e.value.code == "COLLECTOR_SQL_NOT_SELECT"


# ---- allow list ----------------------------------------------------------------------------

def test_allow_list_refuses_a_non_select_query_at_load():
    with pytest.raises(SqlNotSelectError):
        AllowList.from_mapping({"bad": {"sql": "delete from assets", "entity": "assets"}})


def test_allow_list_names_and_toml(tmp_path: Path):
    with pytest.raises(SqlNotAllowedError):
        AllowList.from_mapping({"Bad Name!": {"sql": "select 1", "entity": "assets"}})
    p = tmp_path / "queries.toml"
    p.write_text('[queries.assets]\nsql = "select asset_id from assets"\nentity = "assets"\n'
                 'description = "Equipment master"\nmax_rows = 10\n', encoding="utf-8")
    al = AllowList.from_toml(p)
    q = al.get("assets")
    assert isinstance(q, AllowedQuery) and q.max_rows == 10 and q.entity == "assets"
    assert al.names() == ["assets"]


# ---- running -------------------------------------------------------------------------------

def test_runs_an_allow_listed_query_by_name_with_params(db):
    headers, rows = source(db).run("assets_line1", {"line": "Filler line 1"})
    assert headers == ["Asset ID", "Asset Name", "Make", "Location"]
    assert [r[0] for r in rows] == ["FL1-CAP", "FL1-FILL"]


def test_raw_sql_must_be_an_allow_listed_query_verbatim(db):
    src = source(db)
    headers, rows = src.run_sql("with d as (select * from downtime)   select machine as Machine, line as Line, "
                                "start_time as \"Start Time\", end_time as \"End Time\", reason as Reason from d")
    assert len(rows) == 1 and headers[0] == "Machine"
    with pytest.raises(SqlNotAllowedError) as e:
        src.run_sql("select * from assets")                     # a SELECT, but not allow-listed
    assert e.value.code == "COLLECTOR_SQL_NOT_ALLOWED"
    with pytest.raises(SqlNotSelectError):
        src.run_sql("delete from assets")
    with pytest.raises(SqlNotAllowedError):
        src.run("nope")


def test_unknown_or_missing_params_are_refused(db):
    with pytest.raises(SqlNotAllowedError):
        source(db).run("assets_line1", {})
    with pytest.raises(SqlNotAllowedError):
        source(db).run("assets_line1", {"line": "x", "extra": 1})


def test_row_limit(db):
    al = AllowList.from_mapping({"all": {"sql": "select * from assets", "entity": "assets", "max_rows": 2}})
    with pytest.raises(SqlLimitError):
        SqlSource(lambda: sqlite_readonly(db), al, dialect="sqlite").run("all")


def test_connection_is_read_only_even_if_the_guard_were_bypassed(db):
    con = sqlite_readonly(db)
    with pytest.raises(sqlite3.OperationalError):
        con.execute("insert into assets values ('a','b','c','d')")
    con.close()
    source(db).run("assets_line1", {"line": "Pack line 2"})
    raw = sqlite3.connect(db)
    assert raw.execute("select count(*) from assets").fetchone()[0] == 3
    raw.close()


def test_read_only_session_statements_per_dialect():
    calls: list[str] = []

    class Cur:
        description = [("a",)]

        def execute(self, sql, params=None):
            calls.append(sql)

        def fetchmany(self, n):
            return [] if calls.count("fetch") else []

    class Con:
        def cursor(self):
            return Cur()

        def rollback(self):
            calls.append("rollback")

        def close(self):
            calls.append("close")

    al = AllowList.from_mapping({"q": {"sql": "select a from t", "entity": "assets"}})
    SqlSource(Con, al, dialect="postgres").run("q")
    assert calls[0] == "SET TRANSACTION READ ONLY" and calls[-2:] == ["rollback", "close"]
    calls.clear()
    SqlSource(Con, al, dialect="mysql").run("q")
    assert calls[0] == "START TRANSACTION READ ONLY"
    with pytest.raises(ValueError):
        SqlSource(Con, al, dialect="oracle")


def test_export_csv_into_the_watched_folder(db, tmp_path: Path):
    out = tmp_path / "watched"
    path = export_csv(source(db), "downtime", out)
    assert path.parent == out and path.suffix == ".csv" and path.name.startswith("downtime-")
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["Machine", "Line", "Start Time", "End Time", "Reason"] and len(rows) == 2
    assert not list(out.glob("*.part"))
