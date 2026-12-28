"""Security hardening (brief 295): response headers, rate limits per credential, session age and re-auth.

* ``SecurityHeadersMiddleware``  HSTS, nosniff, frame-ancestors none, referrer policy, on every response
  (errors and 429s too). A route that sets its own Content-Security-Policy (embed panels, the LOI page) keeps it.
* ``SecurityRateLimitMiddleware`` a per-credential bucket on every write (POST/PUT/PATCH/DELETE) and a tighter
  per-address bucket on the sign-in route. The credential is hashed; a raw token or key is never a bucket key.
  Reads stay under the general limiter in ``rate_limit.py``.
* ``recent_auth``                 dependency for admin changes: the person must have typed their credentials in the
  last 15 minutes (token ``auth_time``, else the newest ``amr`` timestamp, else ``iat``) and the session must be younger
  than the maximum. Otherwise 401 with ``X-Reauth-Required: true``. API keys are not sessions and pass.
* ``classify_action``             which audit rows count as admin change, permission change, sign-in or data export.

Settings come from the environment (SECURITY_WRITE_PER_MIN, SECURITY_SIGN_IN_PER_MIN, SECURITY_REAUTH_MINUTES,
SECURITY_SESSION_MAX_HOURS, SECURITY_HSTS) so no shared settings file changes. ``install_security(app)`` wires both
middlewares; see docs/security/asvs.md. No LLM, no database here.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import time
from typing import Any, Awaitable, Callable

from fastapi import Depends, HTTPException, Request
from starlette.responses import JSONResponse

from .errors import error_body
from .rate_limit import EXEMPT_PATHS, UPLOAD_FACTOR, UPLOAD_SUFFIX, InMemoryTokenBucket, RateLimitStore

MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})
SIGN_IN_PATHS = ("/security/sign-in-events", "/auth/")

# ---- headers ---------------------------------------------------------------------------------------------

#: The API returns JSON and files, never pages: nothing may load, nothing may frame it.
API_CSP = "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
HSTS_VALUE = "max-age=31536000; includeSubDomains"


def _headers_for(hsts: bool) -> list[tuple[bytes, bytes]]:
    h = {
        "x-content-type-options": "nosniff",
        "referrer-policy": "no-referrer",
        "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=()",
    }
    if hsts:
        h["strict-transport-security"] = HSTS_VALUE
    return [(k.encode(), v.encode()) for k, v in h.items()]


class SecurityHeadersMiddleware:
    """Pure ASGI. Adds headers without overwriting any the route set."""

    def __init__(self, app, hsts: bool = True):
        self.app = app
        self._base = _headers_for(hsts)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_wrapped(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                have = {k.lower() for k, _ in headers}
                for k, v in self._base:
                    if k not in have:
                        headers.append((k, v))
                if b"content-security-policy" not in have:
                    headers.append((b"content-security-policy", API_CSP.encode()))
                    headers.append((b"x-frame-options", b"DENY"))   # a route that allows framing sets its own CSP
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapped)


# ---- rate limits -----------------------------------------------------------------------------------------

def _header(scope, name: bytes) -> bytes | None:
    for k, v in scope.get("headers") or []:
        if k.lower() == name:
            return v
    return None


def credential_key(scope) -> str:
    """A bucket key for whoever is calling: key or token hash (never the raw value), else the address."""
    for name, tag in ((b"x-api-key", "key"), (b"authorization", "user")):
        v = _header(scope, name)
        if v:
            return f"w:{tag}:" + hashlib.sha256(v).hexdigest()[:16]
    client = scope.get("client")
    return "w:ip:" + (client[0] if client else "unknown")


def _address(scope) -> str:
    fwd = _header(scope, b"x-forwarded-for")
    if fwd:
        return fwd.decode("latin-1").split(",")[0].strip()[:64]
    client = scope.get("client")
    return client[0] if client else "unknown"


class SecurityRateLimitMiddleware:
    """429 ``RATE_LIMITED`` with Retry-After. Install inside the headers middleware so a 429 carries them."""

    def __init__(self, app, write_per_min: int = 120, sign_in_per_min: int = 10, store: RateLimitStore | None = None):
        self.app = app
        self.write_per_min = write_per_min
        self.sign_in_per_min = sign_in_per_min
        self.store = store or InMemoryTokenBucket()

    def _bucket(self, scope) -> tuple[str, int] | None:
        path = scope.get("path", "")
        if path in EXEMPT_PATHS or scope.get("method") not in MUTATING:
            return None
        if path.startswith(SIGN_IN_PATHS) and self.sign_in_per_min > 0:
            return "signin:" + _address(scope), self.sign_in_per_min
        if self.write_per_min > 0:
            if path.endswith(UPLOAD_SUFFIX):          # one collector, four connections, an upload a second each
                return f"upload:{credential_key(scope)}", self.write_per_min * UPLOAD_FACTOR
            return credential_key(scope), self.write_per_min
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        bucket = self._bucket(scope)
        if bucket is None:
            return await self.app(scope, receive, send)
        key, per_min = bucket
        allowed, retry = self.store.take(key, per_min, per_min / 60.0)
        if allowed:
            return await self.app(scope, receive, send)
        resp = JSONResponse(
            status_code=429, content=error_body("RATE_LIMITED", "Too many requests, slow down"),
            headers={"Retry-After": str(max(1, math.ceil(retry))), "x-error-code": "RATE_LIMITED"})
        await resp(scope, receive, send)


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def install_security(app, store: RateLimitStore | None = None) -> None:
    """Add both middlewares. Call after ``api.core.install(app)`` so they sit outside the error mapper."""
    # RATE_LIMIT_PER_MIN=0 is the existing "limits off" switch (stack and load rigs); the write limit follows it.
    write_default = 0 if os.environ.get("RATE_LIMIT_PER_MIN", "").strip() == "0" else 120
    app.add_middleware(SecurityRateLimitMiddleware, write_per_min=_int_env("SECURITY_WRITE_PER_MIN", write_default),
                       sign_in_per_min=_int_env("SECURITY_SIGN_IN_PER_MIN", 10), store=store)
    app.add_middleware(SecurityHeadersMiddleware, hsts=os.environ.get("SECURITY_HSTS", "1") != "0")


# ---- session age and re-authentication -------------------------------------------------------------------

def _claims(token: str) -> dict[str, Any]:
    """Payload of a token that the authenticator has already verified. Unverifiable shapes give {}."""
    try:
        part = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return data if isinstance(data, dict) else {}
    except (IndexError, ValueError):
        return {}


def signed_in_at(claims: dict[str, Any]) -> float | None:
    """When the person last typed their credentials: auth_time, else the newest amr timestamp, else iat."""
    candidates: list[float] = []
    if isinstance(claims.get("auth_time"), (int, float)):
        candidates.append(float(claims["auth_time"]))
    else:
        amr = claims.get("amr")
        if isinstance(amr, list):
            candidates += [float(a["timestamp"]) for a in amr
                           if isinstance(a, dict) and isinstance(a.get("timestamp"), (int, float))]
        if not candidates and isinstance(claims.get("iat"), (int, float)):
            candidates.append(float(claims["iat"]))
    return max(candidates) if candidates else None


class ReauthRequired(HTTPException):
    def __init__(self, message: str):
        super().__init__(401, message, headers={"X-Reauth-Required": "true"})


def recent_auth(principal_dep: Callable[..., Any] | None = None, *, max_age_s: int | None = None,
                session_max_s: int | None = None, clock: Callable[[], float] = time.time):
    """Dependency factory: ``Depends(recent_auth(require("plant:write")))`` returns the principal when the sign-in is
    recent enough. Defaults: 15 minutes (SECURITY_REAUTH_MINUTES) and a 12 hour session (SECURITY_SESSION_MAX_HOURS)."""
    max_age = max_age_s if max_age_s is not None else _int_env("SECURITY_REAUTH_MINUTES", 15) * 60
    session_max = session_max_s if session_max_s is not None else _int_env("SECURITY_SESSION_MAX_HOURS", 12) * 3600

    async def dependency(request: Request, principal=Depends(principal_dep)):
        if getattr(principal, "kind", "user") != "user":
            return principal                      # API keys are not sessions
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            return principal                      # dev mode (no token): nothing to age
        t = signed_in_at(_claims(auth[7:].strip()))
        age = None if t is None else clock() - t
        if age is None or age > session_max:
            raise ReauthRequired("Your session has expired. Sign in again.")
        if age > max_age:
            raise ReauthRequired("Sign in again to make this change.")
        return principal

    return dependency


# ---- audit classification --------------------------------------------------------------------------------

_PERMISSION_ROUTES = re.compile(r"^/(settings/permissions|access/|permissions|line-members|lines/\{[^}]+\}/members|teams)")
_ADMIN_ROUTES = re.compile(r"^/(api-keys|settings/|tenant/|org(/|$)|plants/\{[^}]+\}/security|sso|scim)")
_EXPORT_ROUTES = re.compile(r"(/export(\.csv|\.json|\.zip)?$|/evidence\.zip$|/audit-log/export$)")


def classify_action(method: str | None, route: str | None, action: str | None = None) -> str | None:
    """admin_change | permission_change | sign_in | data_export | None. Pure; routes are templates, not raw paths."""
    if action == "auth.sign_in" or (method == "POST" and route == "/security/sign-in-events"):
        return "sign_in"
    if not route:
        return None
    if _EXPORT_ROUTES.search(route):
        return "data_export"
    if method not in MUTATING:
        return None
    if _PERMISSION_ROUTES.match(route):
        return "permission_change"
    if _ADMIN_ROUTES.match(route):
        return "admin_change"
    return None


__all__ = ["API_CSP", "HSTS_VALUE", "ReauthRequired", "SecurityHeadersMiddleware", "SecurityRateLimitMiddleware",
           "classify_action", "credential_key", "install_security", "recent_auth", "signed_in_at"]
