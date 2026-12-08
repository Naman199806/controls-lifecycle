"""Read-only SQL source (generic SQL, and MES SQL views) on the existing allow-listed `SqlSource`.

Two shapes of query, both SELECT only and allow-listed (collector.sql.allowlist), run with the site's read-only
login inside a read-only transaction that is always rolled back:

  * long:  one row per value, columns (address, ts, value) named by `address_column`, `ts_column`, `value_column`
  * wide:  one row per time, a `ts_column` and one column per signal; the address is the column name

The query takes one parameter, `:since` (the newest time already read), so polling only fetches new rows.
Browse lists the addresses the query returns (long) or its columns (wide).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Literal, Optional, Sequence

from collector.sql.source import SqlSource
from collector.sources.base import MAX_BROWSE, Node, Source, Value, now, utc

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


class SqlSignalSource(Source):
    kind = "sql"

    def __init__(self, sql: SqlSource, query: str, *, shape: Literal["long", "wide"] = "long",
                 address_column: str = "address", ts_column: str = "ts", value_column: str = "value",
                 since_format: Literal["iso", "datetime"] = "iso", poll_seconds: float = 10.0) -> None:
        super().__init__()
        if shape not in ("long", "wide"):
            raise ValueError("shape must be long or wide")
        self._sql = sql
        self.query = query
        self.shape = shape
        self.address_column = address_column
        self.ts_column = ts_column
        self.value_column = value_column
        self.since_format = since_format
        self.poll_seconds = poll_seconds

    async def connect(self) -> None:
        await asyncio.to_thread(self._rows, EPOCH)            # a test query proves the login and the allow list

    async def close(self) -> None:
        await self.unsubscribe()

    def _rows(self, since: datetime) -> list[Value]:
        arg: Any = since.isoformat() if self.since_format == "iso" else since
        headers, data = self._sql.run(self.query, {"since": arg})
        idx = {h.lower(): i for i, h in enumerate(headers)}
        ts_i = idx.get(self.ts_column.lower())
        if ts_i is None:
            raise ValueError(f"the query has no {self.ts_column!r} column")
        out: list[Value] = []
        if self.shape == "long":
            a_i, v_i = idx.get(self.address_column.lower()), idx.get(self.value_column.lower())
            if a_i is None or v_i is None:
                raise ValueError(f"the query needs {self.address_column!r} and {self.value_column!r} columns")
            for r in data:
                ts = utc(r[ts_i])
                if ts is not None and r[a_i] is not None:
                    out.append(Value(address=str(r[a_i]), value=r[v_i], ts=ts))
        else:
            for r in data:
                ts = utc(r[ts_i])
                if ts is None:
                    continue
                for h, i in idx.items():
                    if i != ts_i:
                        out.append(Value(address=headers[i], value=r[i], ts=ts))
        return out

    async def browse(self, path: Optional[str] = None) -> list[Node]:
        vals = await asyncio.to_thread(self._rows, EPOCH)
        addrs = sorted({v.address for v in vals})
        return [Node(address=a, name=a) for a in addrs[:MAX_BROWSE]]

    async def read(self, addresses: Sequence[str]) -> list[Value]:
        latest: dict[str, Value] = {}
        for v in await asyncio.to_thread(self._rows, EPOCH):
            if v.address in addresses and (v.address not in latest or v.ts >= latest[v.address].ts):
                latest[v.address] = v
        return [latest.get(a) or Value(address=a, value=None, ts=now(), good=False) for a in addresses]

    async def _changes(self, addresses: Sequence[str], since: dict[str, datetime]) -> list[Value]:
        lo = min((since.get(a, EPOCH) for a in addresses), default=EPOCH)
        wanted = set(addresses)
        return [v for v in await asyncio.to_thread(self._rows, lo)
                if v.address in wanted and v.ts > since.get(v.address, EPOCH)]


__all__ = ["SqlSignalSource"]
