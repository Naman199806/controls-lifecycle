"""A GET-only HTTP client for plant-side REST sources (historian, MES). It has no other verb.

The httpx client is kept in a private slot; this wrapper exposes `get` and `close` only, and refuses any
request whose method is not GET at the transport level too (an event hook), so a future change cannot send a
POST / PUT / PATCH / DELETE to a plant system by accident. Tokens and passwords come from the collector's local
config (environment variables) and are sent as headers; they are never logged.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

import httpx

from collector.errors import CollectorError


class SourceUnavailable(CollectorError):
    """A plant source could not be reached or answered with an error (retried with backoff)."""

    code = "COLLECTOR_SOURCE_UNAVAILABLE"


class ReadOnlyViolation(CollectorError):
    code = "COLLECTOR_SOURCE_READ_ONLY"


def _only_get(request: httpx.Request) -> None:
    if request.method != "GET":
        raise ReadOnlyViolation(f"plant sources are read-only: refusing {request.method}")


class ReadOnlyHttp:
    __slots__ = ("_c", "base_url")

    def __init__(self, base_url: str, *, headers: Optional[Mapping[str, str]] = None,
                 auth: Optional[tuple[str, str]] = None, verify: Any = True, timeout: float = 15.0,
                 transport: Optional[httpx.BaseTransport] = None) -> None:
        self.base_url = base_url.rstrip("/")
        self._c = httpx.Client(base_url=self.base_url, headers=dict(headers or {}), auth=auth, verify=verify,
                               timeout=timeout, transport=transport, event_hooks={"request": [_only_get]},
                               follow_redirects=False)

    def get(self, path: str, params: Optional[Mapping[str, Any]] = None) -> Any:
        """GET a JSON document. Network errors and non-2xx answers raise SourceUnavailable."""
        try:
            r = self._c.get(path, params=dict(params or {}))
        except httpx.HTTPError as e:
            raise SourceUnavailable(f"plant source unreachable: {type(e).__name__}",
                                    details={"base_url": self.base_url}) from e
        if r.status_code >= 400:
            raise SourceUnavailable(f"plant source answered HTTP {r.status_code}",
                                    details={"base_url": self.base_url, "status": r.status_code})
        try:
            return r.json()
        except ValueError as e:
            raise SourceUnavailable("plant source did not answer with JSON", details={"base_url": self.base_url}) from e

    def close(self) -> None:
        self._c.close()


__all__ = ["ReadOnlyHttp", "ReadOnlyViolation", "SourceUnavailable"]
