"""Token-bucket rate limiting. In-memory store behind a small interface (Redis later)."""
from __future__ import annotations

import hashlib
import math
import time
from typing import Callable, Protocol

from starlette.responses import JSONResponse

from .errors import error_body


class RateLimitStore(Protocol):
    def take(self, key: str, capacity: int, refill_per_sec: float) -> tuple[bool, float]:
        """Return (allowed, retry_after_seconds)."""


class InMemoryTokenBucket:
    def __init__(self, clock: Callable[[], float] = time.monotonic, max_keys: int = 10_000):
        self._clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}
        self._max_keys = max_keys

    def take(self, key: str, capacity: int, refill_per_sec: float) -> tuple[bool, float]:
        now = self._clock()
        tokens, last = self._buckets.get(key, (float(capacity), now))
        tokens = min(float(capacity), tokens + (now - last) * refill_per_sec)
        if tokens >= 1:
            self._buckets[key] = (tokens - 1, now)
            allowed, retry = True, 0.0
        else:
            self._buckets[key] = (tokens, now)
            allowed, retry = False, (1 - tokens) / refill_per_sec
        if len(self._buckets) > self._max_keys:  # drop oldest, bound memory
            for k in sorted(self._buckets, key=lambda k: self._buckets[k][1])[: self._max_keys // 10]:
                self._buckets.pop(k, None)
        return allowed, retry


def client_key(scope) -> str:
    headers = {k: v for k, v in scope["headers"]}
    api_key = headers.get(b"x-api-key")
    if api_key:
        return "key:" + hashlib.sha256(api_key).hexdigest()[:16]  # never store the raw key
    client = scope.get("client")
    return "ip:" + (client[0] if client else "unknown")


EXEMPT_PATHS = {"/health", "/ready"}

#: Brief 363: a collector's uploads have their own, larger allowance. A week kept offline is 15,000 uploads, which at the
#: general limit cannot arrive in hours; backlog uploads already take turns (api.catch_up), so they crowd out nobody.
UPLOAD_SUFFIX = "/collector/signals"
UPLOAD_FACTOR = 10


class RateLimitMiddleware:
    def __init__(self, app, per_minute: int, store: RateLimitStore | None = None):
        self.app = app
        self.per_minute = per_minute
        self.store = store or InMemoryTokenBucket()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or self.per_minute <= 0 or scope["path"] in EXEMPT_PATHS:
            return await self.app(scope, receive, send)
        key, limit = client_key(scope), self.per_minute
        if scope["method"] == "POST" and scope["path"].endswith(UPLOAD_SUFFIX):
            key, limit = f"upload:{key}", limit * UPLOAD_FACTOR
        allowed, retry = self.store.take(key, limit, limit / 60.0)
        if allowed:
            return await self.app(scope, receive, send)
        resp = JSONResponse(
            status_code=429,
            content=error_body("RATE_LIMITED", "Too many requests"),
            headers={"Retry-After": str(max(1, math.ceil(retry))), "x-error-code": "RATE_LIMITED"},
        )
        await resp(scope, receive, send)
