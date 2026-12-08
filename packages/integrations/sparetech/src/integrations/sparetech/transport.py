"""HTTP transport for the SPARETECH connector, read-only by construction.

`check_read_only` runs before every send. Allowed: a GET with no body to one of the documented reads, and
the token request (``POST /v1/oauth/token`` with no body; credentials travel in the Basic header). Both
only to SPARETECH's documented hosts over https. Anything else raises `SparetechWriteRefused`.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Protocol

from .endpoints import API_PREFIX, HOSTS, endpoint_for
from .errors import SparetechInvalidResponse, SparetechUnavailable, SparetechWriteRefused

DEFAULT_TIMEOUT_S = 30.0
MAX_BODY_BYTES = 20 * 1024 * 1024
_HOSTS = {urllib.parse.urlparse(h).hostname for h in HOSTS.values()}


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    params: Mapping[str, str] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)   # credentials / token: never printed
    body: Optional[bytes] = None


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: Any


class Transport(Protocol):
    def send(self, request: HttpRequest) -> HttpResponse: ...


def api_path(url: str) -> str:
    path = urllib.parse.urlparse(url).path
    return path[len(API_PREFIX):] if path.startswith(API_PREFIX + "/") else ""


def check_read_only(request: HttpRequest) -> None:
    p = urllib.parse.urlparse(request.url)
    path = api_path(request.url)
    e = endpoint_for(request.method, path)
    ok = (p.scheme == "https" and p.hostname in _HOSTS and not p.port and request.body is None and e is not None
          and (e.method == "GET" or e.name == "token"))
    if not ok:
        raise SparetechWriteRefused("refused a request that is not a documented SPARETECH read; the connector is "
                                    "read-only", details={"method": request.method, "path": path or "(outside the API)"})


class UrllibTransport:
    def __init__(self, timeout_s: float = DEFAULT_TIMEOUT_S):
        self.timeout_s = timeout_s

    def send(self, request: HttpRequest) -> HttpResponse:
        check_read_only(request)
        url = request.url
        if request.params:
            url += "?" + urllib.parse.urlencode(dict(request.params))
        req = urllib.request.Request(url, headers={"Accept": "application/json", **dict(request.headers)},
                                     method=request.method, data=b"" if request.method == "POST" else None)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:  # noqa: S310 - https, known hosts
                raw = resp.read(MAX_BODY_BYTES + 1)
                if len(raw) > MAX_BODY_BYTES:
                    raise SparetechInvalidResponse("SPARETECH response too large", details={"max_bytes": MAX_BODY_BYTES})
                return HttpResponse(resp.status, dict(resp.headers), _json(raw))
        except urllib.error.HTTPError as e:
            body = e.read(64 * 1024) if e.fp else b""
            return HttpResponse(e.code, dict(e.headers or {}), _json(body, strict=False))
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SparetechUnavailable(f"SPARETECH not reachable: {type(e).__name__}") from None


def _json(raw: bytes, *, strict: bool = True) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        if strict:
            raise SparetechInvalidResponse("SPARETECH response is not JSON") from None
        return None


__all__ = ["HttpRequest", "HttpResponse", "Transport", "UrllibTransport", "api_path", "check_read_only"]
