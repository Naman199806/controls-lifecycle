"""HTTP transport for the CMMS clients, read-only by construction.

Every request goes through `check_read_only` before it is sent:

* GET is allowed.
* POST is allowed only for Fiix's read RPCs (`FindRequest`, `FindByIdRequest`): Fiix's API is a JSON
  RPC where reads are POSTs. Any other RPC (Add/Change/Remove/Batch...) is refused with
  `CmmsWriteRefused` and never leaves the process.
* Nothing else (PUT, PATCH, DELETE...) exists here.

`UrllibTransport` is the real one (stdlib only, timeout on every call). Tests use
`parser.cmms.testing.RecordedTransport`, which replays synthetic recorded JSON: no network in tests.
"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping, Optional, Protocol, Sequence, Union

from .errors import CmmsInvalidResponse, CmmsUnavailable, CmmsWriteRefused

READ_RPCS = frozenset({"FindRequest", "FindByIdRequest"})
DEFAULT_TIMEOUT_S = 30.0
MAX_BODY_BYTES = 20 * 1024 * 1024


ParamValue = Union[str, Sequence[str]]


@dataclass(frozen=True)
class HttpRequest:
    method: Literal["GET", "POST"]
    url: str
    params: Mapping[str, ParamValue] = field(default_factory=dict)   # a list repeats the key (expand=a&expand=b)
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)   # carries the key: never printed
    json: Optional[Mapping[str, Any]] = None


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: Any                         # parsed JSON (None when empty or not JSON)


class Transport(Protocol):
    def send(self, request: HttpRequest) -> HttpResponse: ...


def check_read_only(request: HttpRequest) -> None:
    """Refuse anything that could change the CMMS. Called before every send."""
    if request.method == "GET" and request.json is None:
        return
    if request.method == "POST" and isinstance(request.json, Mapping) and request.json.get("_maCn") in READ_RPCS:
        return
    rpc = request.json.get("_maCn") if isinstance(request.json, Mapping) else None
    raise CmmsWriteRefused("refused a request that could change the CMMS; connectors are read-only",
                           details={"method": request.method, "rpc": rpc})


class UrllibTransport:
    """Real HTTP via urllib (no extra dependency). One request per call; retries live in the client."""

    def __init__(self, timeout_s: float = DEFAULT_TIMEOUT_S):
        self.timeout_s = timeout_s

    def send(self, request: HttpRequest) -> HttpResponse:
        check_read_only(request)
        url = request.url
        if request.params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(dict(request.params), doseq=True)
        if not url.startswith("https://"):
            raise CmmsWriteRefused("CMMS URLs must use https", details={"scheme": url.split(":", 1)[0]})
        data = json.dumps(request.json).encode() if request.json is not None else None
        headers = {"Accept": "application/json", **({"Content-Type": "application/json"} if data is not None else {}),
                   **dict(request.headers)}                      # a client may set its own Content-Type (Fiix)
        req = urllib.request.Request(url, data=data, headers=headers, method=request.method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:  # noqa: S310 - https only, above
                return HttpResponse(resp.status, dict(resp.headers), _json(resp.read(MAX_BODY_BYTES + 1)))
        except urllib.error.HTTPError as e:
            body = e.read(64 * 1024) if e.fp else b""
            return HttpResponse(e.code, dict(e.headers or {}), _json(body, strict=False))
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            reason = getattr(e, "reason", e)
            dns = isinstance(reason, socket.gaierror) or isinstance(e, socket.gaierror)
            raise CmmsUnavailable(f"CMMS not reachable: {type(e).__name__}",
                                  details={"reason": "dns" if dns else "network"}) from None


def _json(raw: bytes, *, strict: bool = True) -> Any:
    if len(raw) > MAX_BODY_BYTES:
        raise CmmsInvalidResponse("CMMS response too large", details={"max_bytes": MAX_BODY_BYTES})
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        if strict:
            raise CmmsInvalidResponse("CMMS response is not JSON") from None
        return None


__all__ = ["DEFAULT_TIMEOUT_S", "READ_RPCS", "HttpRequest", "HttpResponse", "Transport", "UrllibTransport",
           "check_read_only"]
