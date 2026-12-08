"""MES export sources: a REST endpoint (GET) or a SQL view (SELECT), for Ignition, FactoryTalk or anything else.

The MES already knows each machine's state, counts and fault codes; these adapters read the export the plant's
MES team publishes and never call anything that changes the MES.

REST profiles say where the fields are in each JSON record (override any field in the config):

    ignition      Ignition WebDev endpoint returning tag history rows   {tagPath, value, timestamp (epoch ms)}
    factorytalk   FactoryTalk (ProductionCentre / Optix REST export)     {Name, Value, TimeStamp}
    generic       anything else                                          {address, value, ts}

The endpoint gets `since=<ISO time>` so a poll only returns new records; records may sit under `records_path`
(for example "items"). The SQL view is `sql.SqlSignalSource` with the MES view's query on the allow list.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Optional, Sequence

from collector.sources.base import MAX_BROWSE, Node, Source, Value, now, utc
from collector.sources.http import ReadOnlyHttp
from collector.sources.sql import SqlSignalSource

PROFILES: dict[str, dict[str, str]] = {
    "ignition": {"address_field": "tagPath", "value_field": "value", "ts_field": "timestamp", "records_path": ""},
    "factorytalk": {"address_field": "Name", "value_field": "Value", "ts_field": "TimeStamp", "records_path": ""},
    "generic": {"address_field": "address", "value_field": "value", "ts_field": "ts", "records_path": ""},
}


def _dig(obj: Any, path: str) -> Any:
    for part in [p for p in path.split(".") if p]:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(part)
    return obj


class MesRestSource(Source):
    kind = "mes_rest"

    def __init__(self, http: ReadOnlyHttp, path: str, *, profile: str = "generic",
                 address_field: Optional[str] = None, value_field: Optional[str] = None,
                 ts_field: Optional[str] = None, records_path: Optional[str] = None,
                 poll_seconds: float = 15.0) -> None:
        super().__init__()
        if profile not in PROFILES:
            raise ValueError(f"profile must be one of {', '.join(PROFILES)}")
        p = PROFILES[profile]
        self._http = http
        self.path = path
        self.profile = profile
        self.address_field = address_field or p["address_field"]
        self.value_field = value_field or p["value_field"]
        self.ts_field = ts_field or p["ts_field"]
        self.records_path = p["records_path"] if records_path is None else records_path
        self.poll_seconds = poll_seconds

    def _fetch(self, since: Optional[datetime]) -> list[Value]:
        doc = self._http.get(self.path, {"since": since.isoformat()} if since else {})
        recs = _dig(doc, self.records_path) if self.records_path else doc
        out = []
        for r in recs if isinstance(recs, list) else []:
            if not isinstance(r, dict):
                continue
            addr, ts = r.get(self.address_field), utc(r.get(self.ts_field))
            if addr is None or ts is None:
                continue
            out.append(Value(address=str(addr), value=r.get(self.value_field), ts=ts))
        return out

    async def connect(self) -> None:
        await asyncio.to_thread(self._fetch, None)

    async def close(self) -> None:
        await self.unsubscribe()
        self._http.close()

    async def browse(self, path: Optional[str] = None) -> list[Node]:
        addrs = sorted({v.address for v in await asyncio.to_thread(self._fetch, None)})
        return [Node(address=a, name=a) for a in addrs[:MAX_BROWSE]]

    async def read(self, addresses: Sequence[str]) -> list[Value]:
        latest: dict[str, Value] = {}
        for v in await asyncio.to_thread(self._fetch, None):
            if v.address in addresses and (v.address not in latest or v.ts >= latest[v.address].ts):
                latest[v.address] = v
        return [latest.get(a) or Value(address=a, value=None, ts=now(), good=False) for a in addresses]

    async def _changes(self, addresses: Sequence[str], since: dict[str, datetime]) -> list[Value]:
        lo = min((since[a] for a in addresses if a in since), default=None)
        wanted = set(addresses)
        return [v for v in await asyncio.to_thread(self._fetch, lo)
                if v.address in wanted and (v.address not in since or v.ts > since[v.address])]


class MesSqlSource(SqlSignalSource):
    """An MES SQL view (FactoryTalk ProductionCentre, Ignition's MES database, a plant reporting view)."""

    kind = "mes_sql"


__all__ = ["MesRestSource", "MesSqlSource", "PROFILES"]
