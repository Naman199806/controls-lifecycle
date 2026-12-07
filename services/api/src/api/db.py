"""Database access for v3 routes: one engine per DATABASE_URL, tenant-scoped sessions (RLS)."""
from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from typing import Iterator

from fastapi import HTTPException

from .core.auth import Principal
from .core.settings import get_settings

NO_OWNER = "API key has no owner; create keys via /api-keys"


@lru_cache(maxsize=4)
def _engine_for(url: str):
    from store import make_engine
    return make_engine(url)


def get_engine():
    """The process-wide engine for DATABASE_URL. 503 SERVICE_UNAVAILABLE when unset."""
    url = get_settings().DATABASE_URL
    if not url:
        raise HTTPException(status_code=503, detail="Database not configured")
    return _engine_for(url)


def check_owner(principal: Principal) -> Principal:
    """RLS needs a user: legacy/ownerless service keys get 403 FORBIDDEN."""
    if principal.user_id is None:
        raise HTTPException(status_code=403, detail=NO_OWNER)
    return principal


@contextmanager
def tenant_db(principal: Principal) -> Iterator:
    """Yield a TenantSession for the principal's tenant; commits on success, rolls back on error."""
    from store import tenant_session
    check_owner(principal)
    engine = get_engine()
    with tenant_session(engine, principal.tenant_id, principal.user_id) as s:
        yield s


__all__ = ["NO_OWNER", "check_owner", "get_engine", "tenant_db"]
