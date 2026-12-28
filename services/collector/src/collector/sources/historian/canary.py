"""Canary historian read API v2, live source and history reader. GET requests only.

Canary (https://<server>:55236/api/v2, a read-only API token from the collector's local config):
    browse   GET /browseTags?path=&deep=true           -> {tags: [...]}
    read     GET /getLiveData?tags=a,b                 -> {data: {tag: [{t, v, q}]}}
    poll     GET /getTagData?tags=..&startTime=..      -> same shape
    history  GET /getTagData?tags=..&startTime=..&endTime=..&maxSize=..   (backfill, paged by time)
    Quality q >= 192 is good (OPC quality codes).
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Optional, Sequence

from collector.sources.base import MAX_BROWSE, Node, Source, Value, now, utc
from collector.sources.historian.reader import HistorianTag, HistoryReader
from collector.sources.http import ReadOnlyHttp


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

    def _covers(self, resumed: bool) -> bool:
        return True              # the historian recorded it all; the next poll asks from where the last one ended

    async def _changes(self, addresses: Sequence[str], since: dict[str, datetime]) -> list[Value]:
        start = min((since[a] for a in addresses if a in since), default=None)
        doc = await asyncio.to_thread(self._http.get, "/getTagData", self._q(
            tags=",".join(addresses), startTime=start.isoformat() if start else "now-10minutes", endTime="now"))
        return [v for v in self._values(doc) if v.good and (v.address not in since or v.ts > since[v.address])]


__all__ = ["CanarySource", "PiWebApiSource"]


class CanaryHistory(HistoryReader):
    """Canary getTagData for backfill: one tag per request, `maxSize` values, oldest first."""

    kind = "canary"

    def __init__(self, http: ReadOnlyHttp, *, api_token: Optional[str] = None, path: str = "") -> None:
        self._http = http
        self._token = api_token
        self.path = path

    def _q(self, **params: Any) -> dict[str, Any]:
        return {**({"apiToken": self._token} if self._token else {}), **params}

    def tags(self) -> list[HistorianTag]:
        doc = self._http.get("/browseTags", self._q(path=self.path, deep="true"))
        names = doc.get("tags") if isinstance(doc, dict) else None
        return [HistorianTag(address=str(t), name=str(t)) for t in (names or [])[:MAX_BROWSE]]

    def read_page(self, address: str, start: datetime, end: datetime, limit: int) -> list[Value]:
        doc = self._http.get("/getTagData", self._q(tags=address, startTime=start.isoformat(),
                                                    endTime=end.isoformat(), maxSize=limit))
        out = [v for v in CanarySource._values(doc) if v.address == address and start <= v.ts < end]
        return sorted(out, key=lambda v: v.ts)[:limit]

    def close(self) -> None:
        self._http.close()


__all__ = ["CanaryHistory", "CanarySource"]
