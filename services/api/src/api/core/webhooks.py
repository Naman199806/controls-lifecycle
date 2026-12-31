"""Outbound webhooks (brief 296): signing, payload envelope, target-URL policy and the HTTP post.

Every delivery is a JSON POST with:
  X-Racklore-Event       the event type, e.g. ``stop.ended``
  X-Racklore-Delivery    the delivery id (the same id on every retry and replay: receivers dedupe on it)
  X-Racklore-Timestamp   unix seconds when this attempt was signed
  X-Racklore-Signature   ``v1=<hex>``: HMAC-SHA256 of ``"<timestamp>.<raw body>"`` with the subscription secret
Receivers verify with :func:`verify_signature` (constant time, and a tolerance window against replays).
Nothing here talks to a plant system: payloads are facts Racklore already holds.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlparse

API_VERSION = "v1"
TIMEOUT_SECONDS = 10
TOLERANCE_SECONDS = 300
MAX_RESPONSE_BYTES = 2048


def _iso(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return v


def build_body(*, event_id: Any, event_type: str, occurred_at: datetime, payload: dict[str, Any]) -> bytes:
    """The exact bytes that are signed and sent. Stable key order so a replay is byte-identical."""
    doc = {"id": str(event_id), "type": event_type, "api_version": API_VERSION, "occurred_at": _iso(occurred_at),
           "data": payload}
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def sign(secret: str, timestamp: int, body: bytes) -> str:
    mac = hmac.new(secret.encode("utf-8"), f"{timestamp}.".encode("ascii") + body, hashlib.sha256)
    return "v1=" + mac.hexdigest()


def verify_signature(secret: str, timestamp: str | int, body: bytes, signature: str, *,
                     now: float | None = None, tolerance: int = TOLERANCE_SECONDS) -> bool:
    """What a receiver runs. False for a bad signature or a timestamp outside the tolerance window."""
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs((time.time() if now is None else now) - ts) > tolerance:
        return False
    return hmac.compare_digest(sign(secret, ts, body), signature or "")


def headers_for(secret: str, *, delivery_id: Any, event_type: str, body: bytes, now: int | None = None) -> dict[str, str]:
    ts = int(time.time()) if now is None else now
    return {"Content-Type": "application/json", "User-Agent": "Racklore-Webhooks/1",
            "X-Racklore-Event": event_type, "X-Racklore-Delivery": str(delivery_id),
            "X-Racklore-Timestamp": str(ts), "X-Racklore-Signature": sign(secret, ts, body)}


# ---- target policy -------------------------------------------------------------------------------------------

class UnsafeTarget(ValueError):
    """The webhook URL points somewhere a tenant must not make our servers call."""


def _blocked(ip: ipaddress._BaseAddress, allow_private: bool) -> bool:
    ip = getattr(ip, "ipv4_mapped", None) or ip      # ::ffff:10.0.0.5 is 10.0.0.5
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return True                      # includes the cloud metadata address 169.254.169.254
    return (ip.is_private or ip.is_loopback) and not allow_private


def check_target(url: str, *, allow_private: bool, resolve: Callable[[str], list[str]] | None = None) -> None:
    """Raise UnsafeTarget unless ``url`` is http(s) to a public host (private/loopback only when allowed: dev, tests)."""
    u = urlparse(url or "")
    if u.scheme not in ("http", "https") or not u.hostname:
        raise UnsafeTarget("the webhook URL must be http(s) with a host name")
    if u.username or u.password:
        raise UnsafeTarget("the webhook URL must not contain credentials")
    if u.scheme == "http" and not allow_private:
        raise UnsafeTarget("the webhook URL must be https")
    host = u.hostname
    try:
        addrs = [host] if ipaddress.ip_address(host) else []
    except ValueError:
        try:
            addrs = (resolve or _resolve)(host)
        except OSError:
            raise UnsafeTarget("the webhook host does not resolve") from None
    for a in addrs:
        if _blocked(ipaddress.ip_address(a), allow_private):
            raise UnsafeTarget("the webhook URL points to a private or reserved address")


def _resolve(host: str) -> list[str]:
    return sorted({i[4][0] for i in socket.getaddrinfo(host, None)})


# ---- the post ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PostResult:
    ok: bool
    status: int | None
    error: str | None = None


Poster = Callable[[str, bytes, dict[str, str]], PostResult]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # a redirect is a failure: it could point at an internal address
        return None


def _opener(allow_private: bool) -> urllib.request.OpenerDirector:
    """Opens a URL without following redirects, and looks at the address it is really connected to before anything is
    sent: a host name can be answered with a public address when it is checked and a private one a moment later."""
    def guard(conn: http.client.HTTPConnection) -> None:
        peer = conn.sock.getpeername()[0]
        if not conn._tunnel_host and _blocked(ipaddress.ip_address(peer.split("%")[0]), allow_private):
            conn.close()
            raise UnsafeTarget("the webhook URL points to a private or reserved address")

    class Http(http.client.HTTPConnection):
        def connect(self):
            super().connect()
            guard(self)

    class Https(http.client.HTTPSConnection):
        def connect(self):
            super().connect()
            guard(self)

    class HttpHandler(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(Http, req)

    class HttpsHandler(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(Https, req)

    return urllib.request.build_opener(_NoRedirect, HttpHandler, HttpsHandler)


def post(url: str, body: bytes, headers: dict[str, str], *, allow_private: bool = False) -> PostResult:
    """POST once. 2xx is success; anything else (including a redirect or a timeout) is a failed attempt."""
    try:
        check_target(url, allow_private=allow_private)
    except UnsafeTarget as exc:
        return PostResult(False, None, str(exc))
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    opener = _opener(allow_private)
    try:
        with opener.open(req, timeout=TIMEOUT_SECONDS) as resp:
            resp.read(MAX_RESPONSE_BYTES)
            return PostResult(200 <= resp.status < 300, resp.status, None if 200 <= resp.status < 300 else f"HTTP {resp.status}")
    except UnsafeTarget as exc:
        return PostResult(False, None, str(exc))
    except urllib.error.HTTPError as exc:
        return PostResult(False, exc.code, f"HTTP {exc.code}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return PostResult(False, None, f"{type(exc).__name__}: {getattr(exc, 'reason', exc)}"[:300])
