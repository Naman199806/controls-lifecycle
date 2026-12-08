"""Fiix client (read-only). Fiix's API is a JSON RPC: reads are POSTed ``FindRequest`` messages.

Only ``FindRequest`` is ever built here, and `transport.check_read_only` refuses every other RPC
before it is sent. Requests are signed with HMAC-SHA256 over the request URL (without the scheme)
using the secret key; app key, access key, timestamp and signature method go in the query string.
Exact signing details, paging field names and date format are marked unverified in
docs/integrations/cmms.md: tests use synthetic recorded responses.
"""
from __future__ import annotations

import hashlib
import hmac
import time
import urllib.parse
from typing import Any, Callable, Mapping, Optional

from .base import CmmsSnapshot, ReadOnlyClient, advance, changed_since, parse_time
from .transport import HttpRequest, Transport

UPDATED = "dtmDateLastModified"
CLIENT_VERSION = {"major": 2, "minor": 8, "patch": 1}
FIELDS = {
    "Asset": "id, strName, strCode, strMake, strModel, strSerialNumber, intSiteID, intAssetParentID, "
             "strCategory, intPriority, bolIsSite, dtmDateLastModified",
    "Part": "id, strName, strCode, dtmDateLastModified",
    "WorkOrder": "id, strCode, strDescription, intMaintenanceTypeID, dtmDateCreated, dtmDateCompleted, "
                 "dtmDateLastModified",
    "WorkOrderAsset": "id, intWorkOrderID, intAssetID",
    "MaintenanceType": "id, strName",
}


def split_credentials(secret: str) -> tuple[str, str, str]:
    """A Fiix secret is stored as one value 'appKey:accessKey:secretKey'."""
    parts = (secret or "").strip().split(":")
    if len(parts) != 3 or not all(parts):
        from .errors import CmmsAuthError
        raise CmmsAuthError("Fiix credentials must be 'appKey:accessKey:secretKey'")
    return parts[0], parts[1], parts[2]


class FiixClient(ReadOnlyClient):
    kind = "fiix"

    def __init__(self, base_url: str, app_key: str, access_key: str, secret_key: str,
                 transport: Optional[Transport] = None, *, clock: Callable[[], float] = time.time, **kw: Any):
        super().__init__(transport, **kw)
        if not base_url.startswith("https://"):
            base_url = "https://" + base_url.lstrip("/")
        self.base_url = base_url.rstrip("/") + "/api/"
        self._app_key, self._access_key, self._secret = app_key, access_key, secret_key
        self._clock = clock

    def __repr__(self) -> str:  # never shows the keys
        return f"FiixClient(base_url={self.base_url!r})"

    def _signed(self, body: Mapping[str, Any]) -> HttpRequest:
        params = {"service": "cmms", "appKey": self._app_key, "accessKey": self._access_key,
                  "signatureMethod": "HmacSHA256", "signatureVersion": "1",
                  "timestamp": str(int(self._clock() * 1000))}
        url = self.base_url + "?" + urllib.parse.urlencode(params)
        message = url.split("://", 1)[1].encode()
        sig = hmac.new(self._secret.encode(), message, hashlib.sha256).hexdigest()
        return HttpRequest("POST", self.base_url, params=params,
                           headers={"Authorization": sig}, json=dict(body))

    def _find(self, class_name: str, filters: Optional[list[dict]] = None) -> list[dict]:
        out: list[dict] = []
        pages = 0
        while True:
            body: dict[str, Any] = {"_maCn": "FindRequest", "clientVersion": CLIENT_VERSION,
                                    "className": class_name, "fields": FIELDS[class_name],
                                    "maxObjects": self.page_size, "startObjectIndex": len(out)}
            if filters:
                body["filters"] = filters
            got = self._send(self._signed(body))
            page = self._list(got, "objects", class_name)
            out.extend(page)
            pages += 1
            self._check_limits(class_name, pages, len(out))
            total = got.get("totalObjects") if isinstance(got, Mapping) else None
            if len(page) < self.page_size or (isinstance(total, int) and len(out) >= total):
                return out

    def list_assets(self) -> list[dict]:
        return self._find("Asset")

    def list_parts(self) -> list[dict]:
        return self._find("Part")

    def list_work_orders(self, updated_since: Optional[str] = None) -> list[dict]:
        t = parse_time(updated_since) if updated_since else None
        filters = ([{"ql": f"{UPDATED} >= ?", "parameters": [t.strftime("%Y-%m-%d %H:%M:%S")]}] if t else None)
        return changed_since(self._find("WorkOrder", filters), updated_since, UPDATED)

    def list_work_order_assets(self) -> list[dict]:
        return self._find("WorkOrderAsset")

    def list_maintenance_types(self) -> list[dict]:
        return self._find("MaintenanceType")

    def snapshot(self, since: Optional[Mapping[str, str]] = None) -> CmmsSnapshot:
        since = dict(since or {})
        snap = CmmsSnapshot(kind=self.kind, since=since)
        everything = self.list_assets()
        # Fiix keeps sites/locations as assets flagged bolIsSite (unverified): split them out.
        snap.locations = [a for a in everything if a.get("bolIsSite") in (1, True, "1")]
        snap.assets = [a for a in everything if a not in snap.locations]
        snap.parts = self.list_parts()
        snap.work_orders = self.list_work_orders(since.get("work_orders"))
        if snap.work_orders:
            snap.extra["work_order_assets"] = self.list_work_order_assets()
            snap.extra["maintenance_types"] = self.list_maintenance_types()
        for res in ("assets", "locations", "parts", "work_orders"):
            nxt = advance(since.get(res), getattr(snap, res), UPDATED)
            if nxt:
                snap.cursor[res] = nxt
        snap.requests = self.requests
        return snap


__all__ = ["FiixClient", "split_credentials"]
