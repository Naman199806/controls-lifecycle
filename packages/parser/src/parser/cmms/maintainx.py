"""MaintainX REST client (read-only). Field names, paging and sources: docs/integrations/cmms.md.

Checked against MaintainX's OpenAPI document (https://api.getmaintainx.com/v1/openapi.json) and help
pages (https://help.getmaintainx.com/build/...) on 2026-12-10:

* GET /locations, /assets, /parts, /workorders, /assetcriticalities with ``limit`` (max 200) + ``cursor``;
  each page answers ``{"<resource>": [...], "nextCursor": "...", "nextPageUrl": "..."}``.
* Auth: ``Authorization: Bearer <API key>``. A key made for several organizations also needs
  ``x-organization-id`` (else HTTP 400); a single-organization key needs nothing else.
* Manufacturer, model, asset types and custom fields come back only when asked for with ``expand``;
  so do a work order's categories, parts and asset.
* Updated-since filter: ``updatedAt[gte]`` (ISO 8601 UTC). Work orders are filtered again here by
  ``updatedAt``, so a server that ignores the filter only costs bandwidth, never correctness.
"""
from __future__ import annotations

from datetime import timezone
from typing import Any, Mapping, Optional

from .base import CmmsSnapshot, ReadOnlyClient, advance, changed_since, parse_time
from .errors import CmmsRequestError
from .transport import HttpRequest, Transport

BASE_URL = "https://api.getmaintainx.com/v1"
UPDATED = "updatedAt"
UPDATED_SINCE = "updatedAt[gte]"
_PATHS = {"assets": ("/assets", "assets"), "locations": ("/locations", "locations"),
          "parts": ("/parts", "parts"), "work_orders": ("/workorders", "workOrders"),
          "criticalities": ("/assetcriticalities", "assetCriticalities")}
EXPAND: dict[str, tuple[str, ...]] = {
    "assets": ("manufacturer", "model", "asset_types", "extra_fields"),
    "parts": ("vendors", "extra_fields"),
    "work_orders": ("categories", "parts", "asset", "extra_fields"),
}


def since_param(value: Optional[str]) -> Optional[str]:
    """Our cursor (ISO 8601) as MaintainX writes times: 2026-10-20T18:35:34.139Z."""
    t = parse_time(value) if value else None
    if t is None:
        return None
    t = t.astimezone(timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


class MaintainXClient(ReadOnlyClient):
    kind = "maintainx"

    def __init__(self, api_key: str, transport: Optional[Transport] = None, *, base_url: str = BASE_URL,
                 organization_id: Optional[str] = None, **kw: Any):
        super().__init__(transport, **kw)
        self._headers = {"Authorization": f"Bearer {api_key}"}
        if organization_id:
            self._headers["x-organization-id"] = str(organization_id)
        self.base_url = base_url.rstrip("/")

    def __repr__(self) -> str:  # never shows the key
        return f"MaintainXClient(base_url={self.base_url!r})"

    def read_pages(self, resource: str, extra: Optional[Mapping[str, Any]] = None,
                   max_pages: Optional[int] = None) -> tuple[list[dict], bool]:
        """Every record of `resource` (GET only), or the first `max_pages` pages. Returns (records, complete)."""
        path, key = _PATHS[resource]
        out: list[dict] = []
        cursor: Optional[str] = None
        pages = 0
        while True:
            params: dict[str, Any] = {"limit": str(self.page_size), **(extra or {})}
            if EXPAND.get(resource):
                params["expand"] = list(EXPAND[resource])
            if cursor:
                params["cursor"] = cursor
            body = self._send(HttpRequest("GET", self.base_url + path, params=params, headers=self._headers))
            out.extend(self._list(body, key, resource))
            pages += 1
            self._check_limits(resource, pages, len(out))
            nxt = body.get("nextCursor") if isinstance(body, Mapping) else None
            if not nxt or nxt == cursor:
                return out, True
            if max_pages is not None and pages >= max_pages:
                return out, False
            cursor = str(nxt)

    def _pages(self, resource: str, extra: Optional[Mapping[str, Any]] = None) -> list[dict]:
        return self.read_pages(resource, extra)[0]

    def list_assets(self) -> list[dict]:
        return self._pages("assets")

    def list_locations(self) -> list[dict]:
        return self._pages("locations")

    def list_parts(self) -> list[dict]:
        return self._pages("parts")

    def list_criticalities(self) -> list[dict]:
        """Criticality labels by id (assets carry only `criticalityId`). Optional: a plan or key that
        cannot read them leaves criticality to custom fields."""
        try:
            return self._pages("criticalities")
        except CmmsRequestError:
            return []

    def list_work_orders(self, updated_since: Optional[str] = None) -> list[dict]:
        since = since_param(updated_since)
        got = self._pages("work_orders", {UPDATED_SINCE: since} if since else None)
        return changed_since(got, updated_since, UPDATED)

    def snapshot(self, since: Optional[Mapping[str, str]] = None) -> CmmsSnapshot:
        since = dict(since or {})
        snap = CmmsSnapshot(kind=self.kind, since=since)
        snap.locations = self.list_locations()
        snap.assets = self.list_assets()
        snap.parts = self.list_parts()
        snap.extra["criticalities"] = self.list_criticalities()
        snap.work_orders = self.list_work_orders(since.get("work_orders"))
        for res in ("assets", "locations", "parts", "work_orders"):
            nxt = advance(since.get(res), getattr(snap, res), UPDATED)
            if nxt:
                snap.cursor[res] = nxt
        snap.requests = self.requests
        return snap


__all__ = ["BASE_URL", "EXPAND", "MaintainXClient", "since_param"]
