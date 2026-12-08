"""HTTP transport for the Copia connector, read-only by construction.

`check_read_only` runs before every send: only a GET to one of the documented endpoints in
`endpoints.ENDPOINTS`, with no body, on https, may leave the process. Anything else raises
`CopiaWriteRefused`. `UrllibTransport` is the real one (stdlib, timeout on every call, size cap).
Tests use `integrations.copia.testing.RecordedTransport`: no network in tests.
"""
from __future__ import annotations

import ipaddress
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional, Protocol, Sequence, Union

from .endpoints import API_PREFIX, DEFAULT_BASE_URL, endpoint_for
from .errors import CopiaInvalidResponse, CopiaRequestError, CopiaUnavailable, CopiaWriteRefused

DEFAULT_TIMEOUT_S = 30.0
MAX_JSON_BYTES = 20 * 1024 * 1024
MAX_ZIP_BYTES = 60 * 1024 * 1024

ParamValue = Union[str, Sequence[str]]


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    params: Mapping[str, ParamValue] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)   # carries the token: never printed
    body: Optional[bytes] = None
    binary: bool = False            # the answer is a file (ZIP), not JSON


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: Any                       # parsed JSON, or bytes when the request was binary


class Transport(Protocol):
    def send(self, request: HttpRequest) -> HttpResponse: ...


def api_path(url: str) -> str:
    """The path after /public/api/v1 ('' when the URL is not under it)."""
    path = urllib.parse.urlparse(url).path
    return path[len(API_PREFIX):] if path.startswith(API_PREFIX + "/") else ""


def check_read_only(request: HttpRequest) -> None:
    """Refuse anything that is not a documented Copia read. Called before every send."""
    path = api_path(request.url)
    dots = any(seg in (".", "..") or urllib.parse.unquote(seg) in (".", "..") for seg in path.split("/"))
    ok = (request.method == "GET" and request.body is None and request.url.startswith("https://")
          and not dots and endpoint_for("GET", path) is not None)
    if not ok:
        raise CopiaWriteRefused("refused a request that is not a documented Copia read; the connector is read-only",
                                details={"method": request.method, "path": path or "(outside the API)"})


def check_base_url(url: Optional[str]) -> str:
    """The Copia instance address a token is sent to. Copia's cloud by default; a self-hosted instance
    must be https on a DNS name (no IP literal, localhost, port, credentials, path or query), so a
    stored token cannot be pointed at an internal address."""
    raw = (url or "").strip() or DEFAULT_BASE_URL
    p = urllib.parse.urlparse(raw if "://" in raw else "https://" + raw)
    host = (p.hostname or "").lower().rstrip(".")
    bad = (p.scheme != "https" or not host or "." not in host or host == "localhost" or host.endswith(".localhost")
           or p.username or p.password or p.port or p.query or p.fragment or p.path.strip("/") not in ("", "public"))
    if not bad:
        try:
            ipaddress.ip_address(host.strip("[]"))
            bad = True
        except ValueError:
            pass
    if bad:
        raise CopiaRequestError("the Copia address must look like https://app.copia.io (your Copia instance)",
                                details={"field": "base_url"})
    return f"https://{host}"


class UrllibTransport:
    """Real HTTP via urllib. One request per call; retries live in the client."""

    def __init__(self, timeout_s: float = DEFAULT_TIMEOUT_S):
        self.timeout_s = timeout_s

    def send(self, request: HttpRequest) -> HttpResponse:
        check_read_only(request)
        url = request.url
        if request.params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in request.params.items()}, doseq=True)
        accept = "application/zip" if request.binary else "application/json"
        req = urllib.request.Request(url, headers={"Accept": accept, **dict(request.headers)}, method="GET")
        cap = MAX_ZIP_BYTES if request.binary else MAX_JSON_BYTES
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:  # noqa: S310 - https only, checked
                raw = resp.read(cap + 1)
                if len(raw) > cap:
                    raise CopiaInvalidResponse("Copia response too large", details={"max_bytes": cap})
                return HttpResponse(resp.status, dict(resp.headers), raw if request.binary else _json(raw))
        except urllib.error.HTTPError as e:
            body = e.read(64 * 1024) if e.fp else b""
            return HttpResponse(e.code, dict(e.headers or {}), _json(body, strict=False))
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise CopiaUnavailable(f"Copia not reachable: {type(e).__name__}") from None


def _json(raw: bytes, *, strict: bool = True) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        if strict:
            raise CopiaInvalidResponse("Copia response is not JSON") from None
        return None


__all__ = ["DEFAULT_TIMEOUT_S", "MAX_JSON_BYTES", "MAX_ZIP_BYTES", "HttpRequest", "HttpResponse", "Transport",
           "UrllibTransport", "api_path", "check_base_url", "check_read_only"]
