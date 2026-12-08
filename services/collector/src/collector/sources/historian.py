"""Historian REST sources: AVEVA / OSIsoft PI Web API and Canary (read API v2). GET requests only.

PI Web API (https://<server>/piwebapi, Basic or Kerberos via a reverse proxy; a read-only PI identity):
    browse   GET /dataservers                         -> data servers
             GET /dataservers/{webId}/points           -> points (address = the point path, \\\\SERVER\\Tag)
    read     GET /points?path=<path>                   -> the point's WebId (cached)
             GET /streams/{webId}/value                -> {Timestamp, Value, Good}
    poll     GET /streams/{webId}/recorded?startTime=  -> {Items: [{Timestamp, Value, Good}]}
    A digital-state value ({"Name": "Running", "Value": 1}) is read as its name.

Canary (https://<server>:55236/api/v2, a read-only API token from the collector's local config):
    browse   GET /browseTags?path=&deep=true           -> {tags: [...]}
    read     GET /getLiveData?tags=a,b                 -> {data: {tag: [{t, v, q}]}}
    poll     GET /getTagData?tags=..&startTime=..      -> same shape
    Quality q >= 192 is good (OPC quality codes).
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Optional, Sequence

from collector.sources.base import MAX_BROWSE, Node, Source, Value, now, utc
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

    async def _changes(self, addresses: Sequence[str], since: dict[str, datetime]) -> list[Value]:
        return await asyncio.to_thread(self._recorded, list(addresses), dict(since))


class CanarySource(Source):
    kind = "canary"

    def __init__(self, http: ReadOnlyHttp, *, api_token: Optional[str] = None, path: str = "",
                 poll_seconds: float = 10.0) -> None:
        super().__init__()
        self._http = http
        self._token = api_token
        self.path = path
        self.poll_seconds = poll_seconds

    def _q(self, **params: Any) -> dict[str, Any]:
        return {**({"apiToken": self._token} if self._token else {}), **params}

    async def connect(self) -> None:
        await asyncio.to_thread(self._http.get, "/browseTags", self._q(path=self.path, deep="false"))

    async def close(self) -> None:
        await self.unsubscribe()
        self._http.close()

    async def browse(self, path: Optional[str] = None) -> list[Node]:
        doc = await asyncio.to_thread(self._http.get, "/browseTags", self._q(path=path or self.path, deep="true"))
        tags = doc.get("tags") if isinstance(doc, dict) else None
        return [Node(address=str(t), name=str(t)) for t in (tags or [])[:MAX_BROWSE]]

    @staticmethod
    def _values(doc: Any) -> list[Value]:
        data = doc.get("data") if isinstance(doc, dict) else None
        out = []
        for tag, items in (data or {}).items():
            for it in items or []:
                ts = utc(it.get("t"))
                if ts is None:
                    continue
                q = it.get("q", 192)
                out.append(Value(address=tag, value=it.get("v"), ts=ts, good=not isinstance(q, int) or q >= 192))
        return out

    async def read(self, addresses: Sequence[str]) -> list[Value]:
        doc = await asyncio.to_thread(self._http.get, "/getLiveData", self._q(tags=",".join(addresses)))
        latest: dict[str, Value] = {}
        for v in self._values(doc):
            if v.address not in latest or v.ts >= latest[v.address].ts:
                latest[v.address] = v
        return [latest.get(a) or Value(address=a, value=None, ts=now(), good=False) for a in addresses]

    async def _changes(self, addresses: Sequence[str], since: dict[str, datetime]) -> list[Value]:
        start = min((since[a] for a in addresses if a in since), default=None)
        doc = await asyncio.to_thread(self._http.get, "/getTagData", self._q(
            tags=",".join(addresses), startTime=start.isoformat() if start else "now-10minutes", endTime="now"))
        return [v for v in self._values(doc) if v.good and (v.address not in since or v.ts > since[v.address])]


__all__ = ["CanarySource", "PiWebApiSource"]
