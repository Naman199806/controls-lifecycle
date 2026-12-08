"""Read-only CMMS connectors (MaintainX, Fiix): fetch assets, locations, parts and work orders over the
vendor's API and map them to the records a file import produces. Never writes to a CMMS.

    client = make_client("maintainx", secret, config)          # transport injectable for tests
    snap = client.snapshot(since=cursor)                       # GET only (Fiix: read RPC only)
    assets = to_asset_result(snap); orders = to_work_order_result(snap)
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Optional
from urllib.parse import urlparse

from .base import MAX_ITEMS, MAX_PAGES, PAGE_SIZE, CmmsSnapshot, ReadOnlyClient, RetryPolicy, parse_time
from .errors import (
    CmmsAuthError, CmmsError, CmmsInvalidResponse, CmmsLimitError, CmmsRateLimited, CmmsRequestError,
    CmmsUnavailable, CmmsWriteRefused,
)
from .fiix import FiixClient, split_credentials
from .maintainx import BASE_URL as MAINTAINX_BASE_URL
from .maintainx import MaintainXClient
from .mapping import FORMATS, to_asset_result, to_work_order_result
from .transport import HttpRequest, HttpResponse, Transport, UrllibTransport, check_read_only

KINDS = FORMATS
LABELS = {"maintainx": "MaintainX", "fiix": "Fiix"}


_FIIX_HOST = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}\.macmms\.com$")


def check_base_url(kind: str, url: Optional[str]) -> Optional[str]:
    """The only addresses a key is ever sent to. MaintainX: its public API (no override). Fiix:
    https://<company>.macmms.com. Anything else is refused, so a stored key cannot be pointed at
    another host. Returns the normalised URL (None for MaintainX's default)."""
    if kind == "maintainx":
        if url and url.rstrip("/") != MAINTAINX_BASE_URL:
            raise CmmsRequestError("MaintainX uses its public API address; leave the address empty",
                                   details={"field": "base_url"})
        return None
    if kind == "fiix":
        raw = (url or "").strip()
        if not raw:
            raise CmmsRequestError("Fiix needs your Fiix address, for example https://acme.macmms.com",
                                   details={"field": "base_url"})
        p = urlparse(raw if "://" in raw else "https://" + raw)
        host = (p.hostname or "").lower()
        if p.scheme != "https" or not _FIIX_HOST.match(host) or p.port or p.username or p.path.strip("/") not in ("", "api"):
            raise CmmsRequestError("Fiix address must look like https://<company>.macmms.com",
                                   details={"field": "base_url"})
        return f"https://{host}"
    raise CmmsRequestError(f"unknown CMMS {kind!r}", details={"allowed": list(KINDS)})


def make_client(kind: str, secret: str, config: Optional[Mapping[str, Any]] = None,
                transport: Optional[Transport] = None, **kw: Any) -> ReadOnlyClient:
    """A read-only client for `kind`. `secret` is the API key (MaintainX) or
    'appKey:accessKey:secretKey' (Fiix); `config` holds non-secret settings (base_url)."""
    config = dict(config or {})
    base = check_base_url(kind, config.get("base_url"))
    if kind == "maintainx":
        return MaintainXClient(secret, transport, **kw)
    return FiixClient(base or "", *split_credentials(secret), transport=transport, **kw)


__all__ = [
    "KINDS", "LABELS", "MAINTAINX_BASE_URL", "MAX_ITEMS", "MAX_PAGES", "PAGE_SIZE", "CmmsAuthError", "CmmsError",
    "CmmsInvalidResponse", "CmmsLimitError", "CmmsRateLimited", "CmmsRequestError", "CmmsSnapshot",
    "CmmsUnavailable", "CmmsWriteRefused", "FiixClient", "HttpRequest", "HttpResponse", "MaintainXClient",
    "ReadOnlyClient", "RetryPolicy", "Transport", "UrllibTransport", "check_base_url", "check_read_only", "make_client",
    "parse_time", "split_credentials", "to_asset_result", "to_work_order_result",
]
