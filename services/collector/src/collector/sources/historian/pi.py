"""AVEVA / OSIsoft PI Web API, live source and history reader. GET requests only.

PI Web API (https://<server>/piwebapi, Basic or Kerberos via a reverse proxy; a read-only PI identity):
    browse   GET /dataservers                         -> data servers
             GET /dataservers/{webId}/points           -> points (address = the point path, \\\\SERVER\\Tag)
    read     GET /points?path=<path>                   -> the point's WebId (cached)
             GET /streams/{webId}/value                -> {Timestamp, Value, Good}
    poll     GET /streams/{webId}/recorded?startTime=  -> {Items: [{Timestamp, Value, Good}]}
    A digital-state value ({"Name": "Running", "Value": 1}) is read as its name.
    history  GET /streams/{webId}/recorded?startTime=&endTime=&maxCount=&boundaryType=Inside  (backfill, paged by time)
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Optional, Sequence

from collector.sources.base import MAX_BROWSE, Node, Source, Value, now, utc
from collector.sources.historian.reader import HistorianTag, HistoryReader
from collector.sources.http import ReadOnlyHttp


def _items(doc: Any, key: str = "Items") -> list[Any]:
    return list(doc.get(key) or []) if isinstance(doc, dict) else []


def _pi_value(v: Any) -> Any:
    if isinstance(v, dict):                     # digital state
        return v.get("Name", v.get("Value"))
    return v


class PiWebApiSource(Source):
    kind = "pi"

    def __init__(self, http: ReadOnlyHttp, *, data_server: Optional[str] = None, name_filter: str = "*",
                 poll_seconds: float = 10.0) -> None:
        super().__init__()
        self._http = http
        self.data_server = data_server
        self.name_filter = name_filter
        self.poll_seconds = poll_seconds
        self._web_ids: dict[str, str] = {}

    async def connect(self) -> None:
        await asyncio.to_thread(self._http.get, "/dataservers")

    async def close(self) -> None:
        await self.unsubscribe()
        self._http.close()

    def _browse(self) -> list[Node]:
        out: list[Node] = []
        for ds in _items(self._http.get("/dataservers")):
            if self.data_server and ds.get("Name") != self.data_server:
                continue
            pts = self._http.get(f"/dataservers/{ds['WebId']}/points",
                                 {"nameFilter": self.name_filter, "maxCount": MAX_BROWSE})
            for p in _items(pts):
                path = p.get("Path") or f"\\\\{ds.get('Name')}\\{p.get('Name')}"
                self._web_ids[path] = p["WebId"]
                out.append(Node(address=path, name=str(p.get("Name") or path)))
        return out[:MAX_BROWSE]

    async def browse(self, path: Optional[str] = None) -> list[Node]:
        return await asyncio.to_thread(self._browse)

    def _web_id(self, path: str) -> str:
        if path not in self._web_ids:
            self._web_ids[path] = self._http.get("/points", {"path": path})["WebId"]
        return self._web_ids[path]

    def _read(self, addresses: Sequence[str]) -> list[Value]:
        out = []
        for a in addresses:
            doc = self._http.get(f"/streams/{self._web_id(a)}/value")
            ts = utc(doc.get("Timestamp")) or now()
            out.append(Value(address=a, value=_pi_value(doc.get("Value")), ts=ts, good=bool(doc.get("Good", True))))
        return out

    async def read(self, addresses: Sequence[str]) -> list[Value]:
        return await asyncio.to_thread(self._read, list(addresses))

    def _recorded(self, addresses: Sequence[str], since: dict[str, datetime]) -> list[Value]:
        out = []
        for a in addresses:
            params = {"maxCount": 1000}
            params["startTime"] = since[a].isoformat() if a in since else "*-10m"
            doc = self._http.get(f"/streams/{self._web_id(a)}/recorded", params)
            for it in _items(doc):
                ts = utc(it.get("Timestamp"))
                if ts is not None and it.get("Good", True):
                    out.append(Value(address=a, value=_pi_value(it.get("Value")), ts=ts))
        return out

    def _covers(self, resumed: bool) -> bool:
        return True              # the historian recorded it all; the next poll asks from where the last one ended

    async def _changes(self, addresses: Sequence[str], since: dict[str, datetime]) -> list[Value]:
        return await asyncio.to_thread(self._recorded, list(addresses), dict(since))


class PiHistory(HistoryReader):
    """PI Web API history for backfill: recorded values in pages of `limit`, GET only, with a read-only PI identity."""

    kind = "pi"

    def __init__(self, http: ReadOnlyHttp, *, data_server: Optional[str] = None, name_filter: str = "*") -> None:
        self._http = http
        self.data_server = data_server
        self.name_filter = name_filter
        self._web_ids: dict[str, str] = {}

    def tags(self) -> list[HistorianTag]:
        out: list[HistorianTag] = []
        for ds in _items(self._http.get("/dataservers")):
            if self.data_server and ds.get("Name") != self.data_server:
                continue
            pts = self._http.get(f"/dataservers/{ds['WebId']}/points",
                                 {"nameFilter": self.name_filter, "maxCount": MAX_BROWSE})
            for p in _items(pts):
                path = p.get("Path") or f"\\\\{ds.get('Name')}\\{p.get('Name')}"
                self._web_ids[path] = p["WebId"]
                out.append(HistorianTag(address=path, name=str(p.get("Name") or path), description=p.get("Descriptor"),
                                        units=p.get("EngineeringUnits"), data_type=p.get("PointType")))
        return out[:MAX_BROWSE]

    def _web_id(self, path: str) -> str:
        if path not in self._web_ids:
            self._web_ids[path] = self._http.get("/points", {"path": path})["WebId"]
        return self._web_ids[path]

    def read_page(self, address: str, start: datetime, end: datetime, limit: int) -> list[Value]:
        doc = self._http.get(f"/streams/{self._web_id(address)}/recorded", {
            "startTime": start.isoformat(), "endTime": end.isoformat(), "maxCount": limit, "boundaryType": "Inside"})
        out = []
        for it in _items(doc):
            ts = utc(it.get("Timestamp"))
            if ts is not None and start <= ts < end:
                out.append(Value(address=address, value=_pi_value(it.get("Value")), ts=ts, good=bool(it.get("Good", True))))
        return sorted(out, key=lambda v: v.ts)

    def close(self) -> None:
        self._http.close()


__all__ = ["PiHistory", "PiWebApiSource"]
