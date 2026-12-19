"""Per-tenant request health (brief 279): error rate and slowest pages, bounded and in-process.

``MetricsMiddleware`` records one sample per request (route template, status, seconds) under the tenant that
authenticated it; web page timings (``POST /telemetry/web``) land here too. Requests with no tenant (health,
public lookups) are not recorded. Like the metrics registry this is per process: each replica shows its own.
"""
from __future__ import annotations

import threading
from collections import deque
from typing import Optional

MAX_TENANTS = 500
MAX_ROUTES = 100
KEEP_SAMPLES = 50
SLOW_MS = 1500.0


def _p95(values: list[float]) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(round(0.95 * (len(s) - 1))))] if s else 0.0


class _Route:
    __slots__ = ("count", "errors", "ms")

    def __init__(self) -> None:
        self.count = 0
        self.errors = 0
        self.ms: deque = deque(maxlen=KEEP_SAMPLES)


class TenantStats:
    def __init__(self) -> None:
        self._tenants: dict[str, dict[str, _Route]] = {}
        self._lock = threading.Lock()

    def record(self, tenant_id: Optional[str], route: str, status: int, seconds: float, *, kind: str = "api") -> None:
        if not tenant_id:
            return
        key = f"{kind}:{route}"
        with self._lock:
            routes = self._tenants.get(tenant_id)
            if routes is None:
                if len(self._tenants) >= MAX_TENANTS:
                    return
                routes = self._tenants[tenant_id] = {}
            r = routes.get(key)
            if r is None:
                if len(routes) >= MAX_ROUTES:
                    return
                r = routes[key] = _Route()
            r.count += 1
            if status >= 500:
                r.errors += 1
            r.ms.append(seconds * 1000.0)

    def summary(self, tenant_id: str, top: int = 3) -> dict:
        with self._lock:
            routes = {k: (r.count, r.errors, list(r.ms)) for k, r in self._tenants.get(tenant_id, {}).items()}
        api = [(k, v) for k, v in routes.items() if k.startswith("api:")]
        requests = sum(v[0] for _, v in api)
        errors = sum(v[1] for _, v in api)
        slow = sorted(((k.split(":", 1)[1], k.split(":", 1)[0], _p95(v[2]), v[0]) for k, v in routes.items() if v[2]),
                      key=lambda t: t[2], reverse=True)[:top]
        return {"requests": requests, "errors": errors,
                "error_rate": round(errors / requests, 4) if requests else 0.0,
                "slowest": [{"route": r, "kind": kd, "p95_ms": round(ms, 1), "samples": n,
                             "slow": ms >= SLOW_MS} for r, kd, ms, n in slow]}

    def tenants(self) -> list[str]:
        with self._lock:
            return list(self._tenants)

    def clear(self) -> None:
        with self._lock:
            self._tenants.clear()


TENANT_STATS = TenantStats()

__all__ = ["SLOW_MS", "TENANT_STATS", "TenantStats"]
