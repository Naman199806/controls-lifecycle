"""Shared machinery of the read-only CMMS clients: bounded retries with backoff, limits, snapshots.

A client exposes reads only (``list_*`` and ``snapshot``). `tests/cmms/test_clients.py` asserts no
client has a method whose name suggests a write, and every request passes `check_read_only`.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Optional

from .errors import (
    CmmsAuthError, CmmsInvalidResponse, CmmsLimitError, CmmsRateLimited, CmmsRequestError, CmmsUnavailable,
)
from .transport import HttpRequest, Transport, UrllibTransport, check_read_only

PAGE_SIZE = 100
MAX_PAGES = 500              # per resource per sync
MAX_ITEMS = 50_000           # per resource per sync (same bound as a file import)
RESOURCES = ("assets", "locations", "parts", "work_orders")


@dataclass(frozen=True)
class RetryPolicy:
    """Exponential backoff (base * 2**attempt, capped). 429 honours Retry-After up to a cap."""
    max_retries: int = 5
    base_s: float = 1.0
    cap_s: float = 60.0
    max_retry_after_s: float = 300.0

    def delay(self, attempt: int, retry_after: Optional[str] = None) -> float:
        if retry_after:
            try:
                return max(0.0, min(self.max_retry_after_s, float(retry_after)))
            except ValueError:
                pass
        return min(self.cap_s, self.base_s * (2 ** attempt))


@dataclass
class CmmsSnapshot:
    """What one sync read. Reference data (assets, locations, parts) is read in full; work orders only
    since the cursor. `cursor` is the next updated-since per resource (ISO 8601, UTC)."""
    kind: str
    assets: list[dict] = field(default_factory=list)
    locations: list[dict] = field(default_factory=list)
    parts: list[dict] = field(default_factory=list)
    work_orders: list[dict] = field(default_factory=list)
    extra: dict[str, list[dict]] = field(default_factory=dict)     # vendor joins (Fiix types, wo-assets)
    since: dict[str, str] = field(default_factory=dict)            # cursor this sync started from
    cursor: dict[str, str] = field(default_factory=dict)
    requests: int = 0

    def counts(self) -> dict[str, int]:
        return {"assets": len(self.assets), "locations": len(self.locations), "parts": len(self.parts),
                "work_orders": len(self.work_orders)}


def parse_time(value: Any) -> Optional[datetime]:
    """ISO 8601 (Z or offset), 'YYYY-MM-DD HH:MM:SS' (taken as UTC) or epoch milliseconds -> aware UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def advance(cursor: Optional[str], items: list[dict], key: str) -> Optional[str]:
    """The largest updated-at among `items` (or the old cursor when none is later)."""
    best = parse_time(cursor) if cursor else None
    for it in items:
        t = parse_time(it.get(key))
        if t is not None and (best is None or t > best):
            best = t
    return iso(best) if best else cursor


def changed_since(items: list[dict], since: Optional[str], key: str) -> list[dict]:
    """Items updated at or after `since` (all items when there is no cursor or no timestamp)."""
    t0 = parse_time(since) if since else None
    if t0 is None:
        return list(items)
    out = []
    for it in items:
        t = parse_time(it.get(key))
        if t is None or t >= t0:
            out.append(it)
    return out


def _refusal_reason(status: int, body: Any) -> Optional[str]:
    """Why a 4xx happened, as a fixed word (never the vendor's text, which could echo input)."""
    text = str(body.get("error") or body.get("message") or "") if isinstance(body, Mapping) else ""
    if status == 400 and "organization" in text.lower():
        return "needs_organization"        # MaintainX: a multi-organization key needs x-organization-id
    if status in (404, 405):
        return "not_found"                 # usually a wrong address
    return None


class ReadOnlyClient:
    """Base: sends through the transport with bounded retries. Subclasses only build read requests."""
    kind = "cmms"

    def __init__(self, transport: Optional[Transport] = None, *, retry: RetryPolicy = RetryPolicy(),
                 sleep: Callable[[float], None] = time.sleep, page_size: int = PAGE_SIZE,
                 max_pages: int = MAX_PAGES, max_items: int = MAX_ITEMS):
        self._transport = transport or UrllibTransport()
        self._retry = retry
        self._sleep = sleep
        self.page_size = page_size
        self.max_pages = max_pages
        self.max_items = max_items
        self.requests = 0

    def _send(self, request: HttpRequest) -> Any:
        check_read_only(request)
        attempt = 0
        while True:
            try:
                self.requests += 1
                resp = self._transport.send(request)
            except CmmsUnavailable:
                if attempt >= self._retry.max_retries:
                    raise
                self._sleep(self._retry.delay(attempt))
                attempt += 1
                continue
            if 200 <= resp.status < 300:
                wait = self._check_body(resp.body)          # vendor errors inside a 200 (Fiix) raise here
                if wait is None:
                    return resp.body
                if attempt >= self._retry.max_retries:
                    raise CmmsRateLimited(f"{self.kind} still throttles after {attempt} retries",
                                          details={"status": resp.status, "retries": attempt})
                self._sleep(min(self._retry.max_retry_after_s, max(0.0, wait)))
                attempt += 1
                continue
            if resp.status in (401, 403):
                raise CmmsAuthError(f"{self.kind} refused the key (HTTP {resp.status}); check it in "
                                    "Settings > Integrations", details={"status": resp.status})
            retryable = resp.status == 429 or resp.status >= 500
            if not retryable:
                details: dict[str, Any] = {"status": resp.status}
                reason = _refusal_reason(resp.status, resp.body)
                if reason:
                    details["reason"] = reason
                raise CmmsRequestError(f"{self.kind} refused the request (HTTP {resp.status})", details=details)
            if attempt >= self._retry.max_retries:
                err = CmmsRateLimited if resp.status == 429 else CmmsUnavailable
                raise err(f"{self.kind} still answers HTTP {resp.status} after {attempt} retries",
                          details={"status": resp.status, "retries": attempt})
            headers = {k.lower(): v for k, v in (resp.headers or {}).items()}
            # 429: Retry-After when sent; MaintainX documents X-Rate-Limit-Reset (seconds) instead.
            hint = (headers.get("retry-after") or headers.get("x-rate-limit-reset")) if resp.status == 429 else None
            self._sleep(self._retry.delay(attempt, hint))
            attempt += 1

    def _check_body(self, body: Any) -> Optional[float]:
        """A 2xx body that is really an error raises here; a throttle answer returns seconds to wait."""
        return None

    def _check_limits(self, resource: str, pages: int, items: int) -> None:
        if pages > self.max_pages or items > self.max_items:
            raise CmmsLimitError(f"{self.kind} {resource}: more than one sync reads",
                                 details={"resource": resource, "max_pages": self.max_pages,
                                          "max_items": self.max_items})

    @staticmethod
    def _list(body: Any, key: str, resource: str) -> list[dict]:
        if not isinstance(body, Mapping):
            raise CmmsInvalidResponse(f"{resource}: expected a JSON object", details={"resource": resource})
        items = body.get(key)
        if items is None:
            items = []
        if not isinstance(items, list) or not all(isinstance(x, Mapping) for x in items):
            raise CmmsInvalidResponse(f"{resource}: {key!r} is not a list of objects",
                                      details={"resource": resource})
        return [dict(x) for x in items]

    def snapshot(self, since: Optional[Mapping[str, str]] = None) -> CmmsSnapshot:  # pragma: no cover
        raise NotImplementedError


__all__ = ["MAX_ITEMS", "MAX_PAGES", "PAGE_SIZE", "RESOURCES", "CmmsSnapshot", "ReadOnlyClient", "RetryPolicy",
           "advance", "changed_since", "iso", "parse_time"]
