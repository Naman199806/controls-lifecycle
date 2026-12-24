"""Which company a person without a tenant claim acts in (brief 325).

Someone who signs up themselves (the onboarding wizard, or an invite link) has a token with no
``app_metadata.tenant_id``. The database already says where they belong: ``tenant_member``. ``X-Tenant-ID``
only chooses among the caller's own companies; with exactly one it is not needed. Anything else is refused.
Removal and SCIM deprovisioning are still checked on every request (core/deprovision.py).

The production lookup remembers nothing (brief 330): a person removed or given another role must be seen on their
next request, on every instance. ``StoreMemberships`` can remember for ``ttl`` seconds; "none" is never remembered.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from uuid import UUID

CACHE_SECONDS = 60.0
CACHE_MAX = 50_000

#: user_id -> {company id: their role there (owner, admin, member, viewer)}.
Memberships = Callable[[str], Mapping[str, str]]


def tenant_for(user_id: str, header: str | None, memberships: Memberships | None) -> tuple[str, str] | None:
    """(company id, the person's role there), or None."""
    if memberships is None:
        return None
    mine = memberships(user_id)
    tenant = header or (next(iter(mine)) if len(mine) == 1 else None)
    return (tenant, mine[tenant]) if tenant in mine else None


class StoreMemberships:
    def __init__(self, engine, ttl: float = CACHE_SECONDS, clock: Callable[[], float] = time.monotonic):
        self._engine, self._ttl, self._clock = engine, ttl, clock
        self._cache: dict[str, tuple[float, dict[str, str]]] = {}
        self._lock = threading.Lock()

    def _load(self, user_id: str) -> dict[str, str]:
        from store import service_session, tenants

        with service_session(self._engine) as s:
            return {str(m.tenant_id): m.role for m in tenants.list_for_user(s, UUID(user_id))}

    def __call__(self, user_id: str) -> dict[str, str]:
        try:
            UUID(user_id)
        except ValueError:
            return {}
        now = self._clock()
        with self._lock:
            hit = self._cache.get(user_id)
            if hit is not None and hit[0] > now:
                return hit[1]
        found = self._load(user_id)
        if len(found) == 1:          # two or more are read each time: leaving one must show at once
            with self._lock:
                if len(self._cache) >= CACHE_MAX:
                    self._cache.clear()
                self._cache[user_id] = (now + self._ttl, found)
        return found


_lookups: dict[str, StoreMemberships] = {}
_lock = threading.Lock()


def lookup_for_url(url: str) -> StoreMemberships:
    with _lock:
        if url not in _lookups:
            from store import make_engine

            _lookups[url] = StoreMemberships(make_engine(url), ttl=0)
        return _lookups[url]
