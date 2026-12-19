"""Access ends when the identity provider says so (brief 276).

A Supabase access token stays valid for up to an hour. For a person who was deprovisioned (SCIM) or removed from
the company, the API must stop honouring it much sooner: the check below runs on every user request, answered
from a per-process cache that is at most ``CACHE_SECONDS`` old. The worst case is therefore
``CACHE_SECONDS`` (60 s) on an instance that did not take the SCIM call, and instant on the one that did.
The promise we make plant IT is ``MAX_LAG_SECONDS`` (5 minutes); a test pins CACHE_SECONDS well below it.

Fails closed: if membership cannot be read the request is refused (503), like the SSO policy check.
Service principals (API keys) and the dev principal are not checked here: keys have their own revocation.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from uuid import UUID

MAX_LAG_SECONDS = 300
CACHE_SECONDS = 60.0
CACHE_MAX = 50_000

#: (tenant_id, user_id) -> True while the person may use the API.
ActiveLookup = Callable[[str, str], bool]


class CachedActive:
    def __init__(self, loader: ActiveLookup, ttl: float = CACHE_SECONDS, clock: Callable[[], float] = time.monotonic,
                 max_size: int = CACHE_MAX):
        if ttl > MAX_LAG_SECONDS:
            raise ValueError("cache lifetime must stay under the 5 minute deprovisioning promise")
        self._loader, self._ttl, self._clock, self._max = loader, ttl, clock, max_size
        self._cache: dict[tuple[str, str], tuple[float, bool]] = {}
        self._lock = threading.Lock()

    def __call__(self, tenant_id: str, user_id: str) -> bool:
        key, now = (tenant_id, user_id), self._clock()
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None and hit[0] > now:
                return hit[1]
        ok = self._loader(tenant_id, user_id)
        with self._lock:
            if len(self._cache) >= self._max:
                self._cache.clear()
            self._cache[key] = (now + self._ttl, ok)
        return ok

    def forget(self, tenant_id: str, user_id: str) -> None:
        with self._lock:
            self._cache.pop((tenant_id, user_id), None)


def store_loader(engine) -> ActiveLookup:
    def load(tenant_id: str, user_id: str) -> bool:
        from store import scim, service_session

        try:
            t, u = UUID(str(tenant_id)), UUID(str(user_id))
        except ValueError:
            return True                       # dev principals ("dev-tenant") are not database members
        with service_session(engine) as s:
            return scim.is_active(s, t, u)

    return load


_lookups: dict[str, CachedActive] = {}
_lock = threading.Lock()


def lookup_for_url(url: str) -> CachedActive:
    with _lock:
        if url not in _lookups:
            from store import make_engine

            _lookups[url] = CachedActive(store_loader(make_engine(url)))
        return _lookups[url]


def forget(tenant_id: str, user_id: str) -> None:
    """Called by the SCIM endpoint so this instance applies the change at once."""
    with _lock:
        lks = list(_lookups.values())
    for lk in lks:
        lk.forget(tenant_id, user_id)


__all__ = ["CACHE_SECONDS", "CachedActive", "MAX_LAG_SECONDS", "forget", "lookup_for_url", "store_loader"]
