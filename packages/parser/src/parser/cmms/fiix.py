"""Fiix client (read-only). Fiix's API is a JSON RPC: reads are POSTed ``FindRequest`` messages.

Only ``FindRequest`` is ever built here, and `transport.check_read_only` refuses every other RPC
before it is sent. Checked on 2026-12-10 against Fiix's official JavaScript client
(https://github.com/fiixlabs/fiix-cmms-client-js, src/fiix-cmms-client.js), its Java API classes
(https://github.com/fiixlabs/fiix-cmms-api) and the API reference
(https://fiixlabs.github.io/api-documentation/, pages under views/code/):

* POST ``https://<tenant>.macmms.com/api/?action=FindRequest&service=cmms&accessKey=..&appKey=..
  &timestamp=<ms>&signatureVersion=1&signatureMethod=HmacSHA256``, body JSON sent as ``text/plain``.
* Header ``Authorization`` = lower-case hex HMAC-SHA256(secret key, that full URI without the scheme).
* Paging: body ``maxObjects`` + ``startIndex``; answer ``objects`` (+ ``totalObjects``). We stop on a
  short page, never on ``totalObjects`` alone (the docs do not say whether it is the page or the total).
* Errors come back as HTTP 200 with an ``error`` object (``code``, ``message``); code 1100 means
  "throttled, retry after ``error.object.P_CLIENT_AUTO_RETRY_WAIT_ADVISORY_MS``".
* There is no ``Part`` class: parts are assets whose ``intKind`` is 4 (Parts and Supplies); 1 is
  Locations and Facilities, 2 Equipment, 3 Tools. Every class carries ``intUpdated`` (epoch ms).
"""
from __future__ import annotations

import hashlib
import hmac
import time
import urllib.parse
from typing import Any, Callable, Mapping, Optional

from .base import CmmsSnapshot, ReadOnlyClient, advance, changed_since, parse_time
from .errors import CmmsAuthError, CmmsRequestError
from .transport import HttpRequest, Transport

UPDATED = "intUpdated"
CLIENT_VERSION = {"major": 2, "minor": 8, "patch": 1}
KIND_FACILITY, KIND_EQUIPMENT, KIND_TOOL, KIND_PART = 1, 2, 3, 4
THROTTLED = 1100
FIELDS = {
    "Asset": "id, strName, strCode, strMake, strModel, strSerialNumber, intSiteID, intAssetLocationID, "
             "intAssetParentID, intCategoryID, intKind, bolIsSite, strCriticality, intUpdated",
    "AssetCategory": "id, strName, intSysCode",
    "WorkOrder": "id, strCode, strDescription, intMaintenanceTypeID, intPriorityID, dtmDateCreated, "
                 "dtmDateCompleted, intUpdated",
    "WorkOrderAsset": "id, intWorkOrderID, intAssetID",
    "MaintenanceType": "id, strName, intSysCode",
}
_AUTH_WORDS = ("auth", "signature", "credential", "access key", "accesskey", "appkey", "app key", "permission",
               "not allowed", "denied", "forbidden", "login")


def split_credentials(secret: str) -> tuple[str, str, str]:
    """A Fiix secret is stored as one value 'appKey:accessKey:secretKey'."""
    parts = (secret or "").strip().split(":")
    if len(parts) != 3 or not all(parts):
        raise CmmsAuthError("Fiix credentials must be 'appKey:accessKey:secretKey'")
    return parts[0], parts[1], parts[2]


def _kind(asset: Mapping[str, Any]) -> Optional[int]:
    try:
        return int(asset.get("intKind")) if asset.get("intKind") not in (None, "") else None
    except (TypeError, ValueError):
        return None


def is_location(asset: Mapping[str, Any]) -> bool:
    return asset.get("bolIsSite") in (1, True, "1", "true") or _kind(asset) == KIND_FACILITY


def is_part(asset: Mapping[str, Any]) -> bool:
    return _kind(asset) == KIND_PART


def is_machine(asset: Mapping[str, Any]) -> bool:
    """Equipment (or an asset whose kind was not returned). Tools, parts and places are not machines."""
    return not is_location(asset) and _kind(asset) in (None, KIND_EQUIPMENT)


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
        # Same parameters, same order as Fiix's own client: the server signs the URI it receives.
        params = {"action": str(body.get("_maCn")), "service": "cmms", "accessKey": self._access_key,
                  "appKey": self._app_key, "timestamp": str(int(self._clock() * 1000)),
                  "signatureVersion": "1", "signatureMethod": "HmacSHA256"}
        url = self.base_url + "?" + urllib.parse.urlencode(params)
        message = url.split("://", 1)[1].encode()
        sig = hmac.new(self._secret.encode(), message, hashlib.sha256).hexdigest()
        return HttpRequest("POST", self.base_url, params=params,
                           headers={"Authorization": sig, "Content-Type": "text/plain"}, json=dict(body))

    def _check_body(self, body: Any) -> Optional[float]:
        err = body.get("error") if isinstance(body, Mapping) else None
        if not err:
            return None
        err = err if isinstance(err, Mapping) else {}
        try:
            code = int(err.get("code") or 0)
        except (TypeError, ValueError):
            code = 0
        if code == THROTTLED:
            obj = err.get("object") if isinstance(err.get("object"), Mapping) else {}
            try:
                return float(obj.get("P_CLIENT_AUTO_RETRY_WAIT_ADVISORY_MS")) / 1000.0
            except (TypeError, ValueError):
                return 5.0
        # The vendor's message is only used to classify, never repeated (it could echo input).
        text = str(err.get("message") or "").lower()
        if any(w in text for w in _AUTH_WORDS):
            raise CmmsAuthError("fiix refused the keys or their user lacks access", details={"fiix_code": code})
        raise CmmsRequestError("fiix refused the request", details={"fiix_code": code})

    def read_pages(self, class_name: str, filters: Optional[list[dict]] = None,
                   max_pages: Optional[int] = None) -> tuple[list[dict], bool]:
        """Every object of `class_name` (FindRequest only), or the first `max_pages` pages. (objects, complete)"""
        out: list[dict] = []
        pages = 0
        while True:
            body: dict[str, Any] = {"_maCn": "FindRequest", "clientVersion": CLIENT_VERSION,
                                    "className": class_name, "fields": FIELDS[class_name],
                                    "maxObjects": self.page_size, "startIndex": len(out)}
            if filters:
                body["filters"] = filters
            got = self._send(self._signed(body))
            page = self._list(got, "objects", class_name)
            out.extend(page)
            pages += 1
            self._check_limits(class_name, pages, len(out))
            if len(page) < self.page_size:
                return out, True
            if max_pages is not None and pages >= max_pages:
                return out, False

    def _find(self, class_name: str, filters: Optional[list[dict]] = None) -> list[dict]:
        return self.read_pages(class_name, filters)[0]

    def list_assets(self) -> list[dict]:
        """Every asset, including places (sites, facilities) and parts; `snapshot` splits them."""
        return self._find("Asset")

    def list_categories(self) -> list[dict]:
        return self._find("AssetCategory")

    def list_work_orders(self, updated_since: Optional[str] = None) -> list[dict]:
        t = parse_time(updated_since) if updated_since else None
        filters = [{"ql": f"{UPDATED} >= ?", "parameters": [int(t.timestamp() * 1000)]}] if t else None
        return changed_since(self._find("WorkOrder", filters), updated_since, UPDATED)

    def list_work_order_assets(self) -> list[dict]:
        return self._find("WorkOrderAsset")

    def list_maintenance_types(self) -> list[dict]:
        return self._find("MaintenanceType")

    def snapshot(self, since: Optional[Mapping[str, str]] = None) -> CmmsSnapshot:
        since = dict(since or {})
        snap = CmmsSnapshot(kind=self.kind, since=since)
        everything = self.list_assets()
        snap.locations = [a for a in everything if is_location(a)]
        snap.parts = [a for a in everything if is_part(a)]
        snap.assets = [a for a in everything if is_machine(a)]
        snap.extra["asset_categories"] = self.list_categories()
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


__all__ = ["FiixClient", "is_location", "is_machine", "is_part", "split_credentials"]
