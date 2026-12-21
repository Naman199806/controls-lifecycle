"""Ignition tag history for backfill, two read-only ways. Ignition's live data already arrives over OPC UA or MQTT, so there is no live source here.

1. Gateway API: a read-only WebDev resource on the gateway (plant IT adds it, docs/integrations/historian.md has the script), GET only.
       GET {base}/system/webdev/{project}/tags?path=<folder>                 -> {"tags": [{"path", "description", "units", "dataType"}]}
       GET {base}/system/webdev/{project}/history?path=&start=&end=&limit=   -> {"records": [{"t": epoch ms, "v": value, "q": 192}]}
2. The historian's own SQL tables (`sqlth_te` tag names, `sqlt_data_<driver>_<YYYY>_<MM>` values), through the allow-listed
   SELECT-only `SqlSource` with a read-only database login. `ignition_allow_list()` writes the allow list for the months asked for.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from collector.sql.source import SqlSource
from collector.sources.base import MAX_BROWSE, Value, utc
from collector.sources.historian.reader import HistorianTag, HistoryReader
from collector.sources.http import ReadOnlyHttp

TAG_QUERY = "ignition_tags"
DATA_QUERY = "ignition_data"
_PROJECT = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_GOOD_INTEGRITY = 192


def _ms(ts: datetime) -> int:
    return int(ts.astimezone(timezone.utc).timestamp() * 1000)


def _good(q: Any) -> bool:
    return not isinstance(q, int) or isinstance(q, bool) or q >= _GOOD_INTEGRITY


class IgnitionGatewayHistory(HistoryReader):
    kind = "ignition"

    def __init__(self, http: ReadOnlyHttp, *, project: str, path: str = "") -> None:
        if not _PROJECT.match(project):
            raise ValueError("project must be letters, digits, '.', '_' or '-'")
        self._http = http
        self._base = f"/system/webdev/{project}"
        self.path = path

    def tags(self) -> list[HistorianTag]:
        doc = self._http.get(f"{self._base}/tags", {"path": self.path})
        items = doc.get("tags") if isinstance(doc, dict) else None
        return [HistorianTag(address=str(t["path"]), name=str(t["path"]), description=t.get("description"),
                             units=t.get("units"), data_type=t.get("dataType"))
                for t in (items or [])[:MAX_BROWSE] if isinstance(t, dict) and t.get("path")]

    def read_page(self, address: str, start: datetime, end: datetime, limit: int) -> list[Value]:
        doc = self._http.get(f"{self._base}/history", {"path": address, "start": _ms(start), "end": _ms(end), "limit": limit})
        out = []
        for r in (doc.get("records") if isinstance(doc, dict) else None) or []:
            ts = utc(r.get("t"))
            if ts is not None and start <= ts < end:
                out.append(Value(address=address, value=r.get("v"), ts=ts, good=_good(r.get("q", _GOOD_INTEGRITY))))
        return sorted(out, key=lambda v: v.ts)[:limit]

    def close(self) -> None:
        self._http.close()


def _months(start: datetime, end: datetime) -> list[tuple[int, int]]:
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def ignition_allow_list(start: datetime, end: datetime, *, driver_id: int = 1, dialect: str = "mssql") -> dict[str, dict[str, Any]]:
    """The two allow-listed SELECTs for `AllowList.from_mapping`: the tag list, and one tag's values over the months covering [start, end]."""
    if not isinstance(driver_id, int) or driver_id < 0:
        raise ValueError("driver_id must be a whole number")
    parts = " UNION ALL ".join(
        f"SELECT t_stamp, floatvalue, intvalue, stringvalue, dataintegrity FROM sqlt_data_{driver_id}_{y:04d}_{m:02d} WHERE tagid = :tagid"
        for y, m in _months(start.astimezone(timezone.utc), end.astimezone(timezone.utc)))
    top, tail = ("TOP (:n) ", "") if dialect == "mssql" else ("", " LIMIT :n")
    data = (f"SELECT {top}t_stamp, floatvalue, intvalue, stringvalue, dataintegrity FROM ({parts}) d "
            f"WHERE t_stamp >= :start_ms AND t_stamp < :end_ms ORDER BY t_stamp{tail}")
    return {
        TAG_QUERY: {"sql": "SELECT id, tagpath FROM sqlth_te WHERE retired IS NULL ORDER BY tagpath", "entity": "tags",
                    "max_rows": MAX_BROWSE, "description": "Ignition historian tag names"},
        DATA_QUERY: {"sql": data, "entity": "signals", "params": ["tagid", "start_ms", "end_ms", "n"], "max_rows": 100_000,
                     "description": "One tag's recorded values, oldest first"},
    }


class IgnitionSqlHistory(HistoryReader):
    kind = "ignition_sql"

    def __init__(self, sql: SqlSource) -> None:
        self._sql = sql
        self._ids: dict[str, int] = {}

    def tags(self) -> list[HistorianTag]:
        _h, rows = self._sql.run(TAG_QUERY, {})
        self._ids = {str(r[1]): int(r[0]) for r in rows}
        return [HistorianTag(address=p, name=p) for p in sorted(self._ids)[:MAX_BROWSE]]

    def read_page(self, address: str, start: datetime, end: datetime, limit: int) -> list[Value]:
        if address not in self._ids:
            self.tags()
        if address not in self._ids:
            raise KeyError(f"{address!r} is not a tag in this historian")
        _h, rows = self._sql.run(DATA_QUERY, {"tagid": self._ids[address], "start_ms": _ms(start), "end_ms": _ms(end), "n": limit})
        out = []
        for t, f, i, s, q in rows:
            ts = utc(int(t))
            value = f if f is not None else i if i is not None else s
            if ts is not None:
                out.append(Value(address=address, value=value, ts=ts, good=value is not None and _good(q)))
        return sorted(out, key=lambda v: v.ts)[:limit]


__all__ = ["DATA_QUERY", "IgnitionGatewayHistory", "IgnitionSqlHistory", "TAG_QUERY", "ignition_allow_list"]
