"""Run allow-listed SELECT queries against a plant database, read-only, and hand back rows.

For plants whose data lives in SQL Server, Postgres or MySQL behind Power BI. Three locks, any one of
which stops a write: (1) the site's read-only database login (docs/migration/sql-database.md), (2) a
read-only transaction where the database supports one, and every session ends in a rollback, (3) only
allow-listed SELECT text runs (checked at load and again before every run). No query text is logged.
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

from .allowlist import AllowedQuery, AllowList
from .errors import SqlLimitError, SqlNotAllowedError
from .guard import assert_select_only

DIALECTS = ("sqlite", "postgres", "mysql", "mssql")
_READ_ONLY = {"postgres": "SET TRANSACTION READ ONLY", "mysql": "START TRANSACTION READ ONLY"}
_PARAM = re.compile(r"(?<![:\w]):([a-zA-Z_][a-zA-Z0-9_]*)")
FETCH = 1000


def sqlite_readonly(path: str | Path) -> sqlite3.Connection:
    """Open a SQLite file read-only (the file cannot be created or changed through this connection)."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.execute("PRAGMA query_only = ON")
    return con


def _bind(sql: str, params: Mapping[str, Any], dialect: str) -> tuple[str, Any]:
    """`:name` placeholders in the allow list -> the driver's paramstyle."""
    if dialect == "sqlite":
        return sql, dict(params)
    if dialect in ("postgres", "mysql"):
        return _PARAM.sub(lambda m: f"%({m.group(1)})s", sql), dict(params)
    order: list[str] = []

    def q(m: re.Match) -> str:
        order.append(m.group(1))
        return "?"
    text = _PARAM.sub(q, sql)                      # mssql (pyodbc): qmark
    return text, tuple(params[n] for n in order)


class SqlSource:
    """`connect` returns a DB-API connection made with the site's read-only login."""

    def __init__(self, connect: Callable[[], Any], allow_list: AllowList, *, dialect: str = "mssql"):
        if dialect not in DIALECTS:
            raise ValueError(f"dialect must be one of {DIALECTS}")
        self._connect = connect
        self.allow_list = allow_list
        self.dialect = dialect

    def run(self, name: str, params: Optional[Mapping[str, Any]] = None) -> tuple[list[str], list[tuple]]:
        return self._execute(self.allow_list.get(name), params or {})

    def run_sql(self, sql: str, params: Optional[Mapping[str, Any]] = None) -> tuple[list[str], list[tuple]]:
        """Raw text is accepted only when it is an allow-listed query verbatim (whitespace aside)."""
        assert_select_only(sql)
        return self._execute(self.allow_list.match(sql), params or {})

    def _execute(self, q: AllowedQuery, params: Mapping[str, Any]) -> tuple[list[str], list[tuple]]:
        if set(params) != set(q.params):
            raise SqlNotAllowedError(f"query {q.name!r} takes exactly the parameters {list(q.params)}",
                                     details={"expected": list(q.params), "given": sorted(params)})
        assert_select_only(q.sql)
        sql, bound = _bind(q.sql, params, self.dialect)
        con = self._connect()
        try:
            cur = con.cursor()
            if self.dialect in _READ_ONLY:
                cur.execute(_READ_ONLY[self.dialect])
            cur.execute(sql, bound)
            headers = [str(d[0]) for d in (cur.description or [])]
            out: list[tuple] = []
            while True:
                chunk = cur.fetchmany(FETCH)
                if not chunk:
                    break
                out.extend(tuple(r) for r in chunk)
                if len(out) > q.max_rows:
                    raise SqlLimitError(f"query {q.name!r} returned more than {q.max_rows} rows; narrow it",
                                        details={"max_rows": q.max_rows})
            return headers, out
        finally:
            try:
                con.rollback()                     # nothing is ever committed
            finally:
                con.close()


__all__ = ["DIALECTS", "SqlSource", "sqlite_readonly"]
