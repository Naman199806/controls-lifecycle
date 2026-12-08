"""MaintainX REST client (read-only). Field names and paging: see docs/integrations/cmms.md.

GET /assets, /locations, /parts, /workorders with ``limit`` + ``cursor``; each page answers
``{"<resource>": [...], "nextCursor": "..."}``. Auth: ``Authorization: Bearer <API key>``.
Work orders are asked for with ``updatedAtFrom`` (unverified filter name) and filtered again here
by ``updatedAt``, so a server that ignores the filter only costs bandwidth, never correctness.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from .base import CmmsSnapshot, ReadOnlyClient, advance, changed_since
from .transport import HttpRequest, Transport

BASE_URL = "https://api.getmaintainx.com/v1"
UPDATED = "updatedAt"
_PATHS = {"assets": ("/assets", "assets"), "locations": ("/locations", "locations"),
          "parts": ("/parts", "parts"), "work_orders": ("/workorders", "workOrders")}


class MaintainXClient(ReadOnlyClient):
    kind = "maintainx"

    def __init__(self, api_key: str, transport: Optional[Transport] = None, *, base_url: str = BASE_URL,
                 **kw: Any):
        super().__init__(transport, **kw)
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self.base_url = base_url.rstrip("/")

    def __repr__(self) -> str:  # never shows the key
        return f"MaintainXClient(base_url={self.base_url!r})"

    def _pages(self, resource: str, extra: Optional[Mapping[str, str]] = None) -> list[dict]:
        path, key = _PATHS[resource]
        out: list[dict] = []
        cursor: Optional[str] = None
        pages = 0
        while True:
            params = {"limit": str(self.page_size), **(extra or {})}
            if cursor:
                params["cursor"] = cursor
            body = self._send(HttpRequest("GET", self.base_url + path, params=params, headers=self._headers))
            out.extend(self._list(body, key, resource))
            pages += 1
            self._check_limits(resource, pages, len(out))
            nxt = body.get("nextCursor") if isinstance(body, Mapping) else None
            if not nxt or nxt == cursor:
                return out
            cursor = str(nxt)

    def list_assets(self) -> list[dict]:
        return self._pages("assets")

    def list_locations(self) -> list[dict]:
        return self._pages("locations")

    def list_parts(self) -> list[dict]:
        return self._pages("parts")

    def list_work_orders(self, updated_since: Optional[str] = None) -> list[dict]:
        got = self._pages("work_orders", {"updatedAtFrom": updated_since} if updated_since else None)
        return changed_since(got, updated_since, UPDATED)

    def snapshot(self, since: Optional[Mapping[str, str]] = None) -> CmmsSnapshot:
        since = dict(since or {})
        snap = CmmsSnapshot(kind=self.kind, since=since)
        snap.locations = self.list_locations()
        snap.assets = self.list_assets()
        snap.parts = self.list_parts()
        snap.work_orders = self.list_work_orders(since.get("work_orders"))
        for res in ("assets", "locations", "parts", "work_orders"):
            nxt = advance(since.get(res), getattr(snap, res), UPDATED)
            if nxt:
                snap.cursor[res] = nxt
        snap.requests = self.requests
        return snap


__all__ = ["BASE_URL", "MaintainXClient"]
