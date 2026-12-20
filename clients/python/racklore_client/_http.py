"""Transport, errors and paging for the Racklore client. Standard library only."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Iterator

#: Sent as "leave this field out": distinct from None, which a PATCH uses to clear a field.
UNSET: Any = type("Unset", (), {"__repr__": lambda self: "UNSET", "__bool__": lambda self: False})()

Transport = Callable[[str, str, dict[str, str], "bytes | None"], "tuple[int, bytes]"]


class RackloreError(Exception):
    """The API answered with an error: ``status``, the stable ``code`` (e.g. NOT_FOUND), ``message``, ``request_id``."""

    def __init__(self, status: int, code: str, message: str, request_id: str | None = None):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.message, self.request_id = status, code, message, request_id


def urllib_transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - the caller chooses the base URL
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


class Client:
    def __init__(self, base_url: str, api_key: str, *, transport: Transport | None = None):
        self.base_url = base_url.rstrip("/")
        self._key = api_key
        self._transport = transport or urllib_transport

    def _call(self, method: str, path: str, *, query: dict[str, Any] | None = None, body: dict[str, Any] | None = None) -> Any:
        q = {k: _fmt(v) for k, v in (query or {}).items() if v is not UNSET and v is not None}
        url = self.base_url + path + ("?" + urllib.parse.urlencode(q) if q else "")
        headers = {"X-API-Key": self._key, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps({k: v for k, v in body.items() if v is not UNSET}).encode("utf-8")
            headers["Content-Type"] = "application/json"
        status, raw = self._transport(method, url, headers, data)
        doc = json.loads(raw) if raw else None
        if status >= 400:
            err = (doc or {}).get("error") or {}
            raise RackloreError(status, err.get("code", "ERROR"), err.get("message") or (doc or {}).get("detail", ""), err.get("request_id"))
        return doc

    def _pages(self, fn: Callable[..., dict[str, Any]], **kw: Any) -> Iterator[dict[str, Any]]:
        """Every item of a list call, following ``next_cursor`` until the end."""
        cursor = kw.pop("cursor", UNSET)
        while True:
            page = fn(cursor=cursor, **kw)
            yield from page["items"]
            cursor = page.get("next_cursor")
            if not cursor:
                return


def _fmt(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if hasattr(v, "isoformat"):
        s = v.isoformat()
        return s.replace("+00:00", "Z")
    return str(v)
