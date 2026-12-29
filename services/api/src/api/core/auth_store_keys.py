"""Persistent `KeyStore` backed by the store's `api_key` table (brief 30).

Implements the core.auth `KeyStore` protocol: `lookup(api_key) -> ApiKeyRecord | None`.
Only the sha256 of the presented key reaches the database; the key itself is never logged.
Revoked keys are rejected. `last_used_at` is touched at most once a minute (store-side throttle).

Wiring (see PR integration notes): `get_authenticator()` uses
`StoreKeyStore.from_url(settings.DATABASE_URL)` when DATABASE_URL is set, else the env store.
"""
from __future__ import annotations

import hmac
import logging
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Any

from store import api_keys, make_engine, service_session

from .auth import ApiKeyRecord

log = logging.getLogger("api.auth.keys")

SessionFactory = Callable[[], AbstractContextManager[Any]]


class StoreKeyStore:
    """Looks persistent keys up by hash as the service role (the tenant is unknown until found)."""

    def __init__(self, session_factory: SessionFactory, repo: Any = api_keys) -> None:
        self._session = session_factory
        self._repo = repo

    @classmethod
    def from_engine(cls, engine) -> StoreKeyStore:
        @contextmanager
        def factory() -> Iterator[Any]:
            with service_session(engine) as s:
                yield s

        return cls(factory)

    @classmethod
    def from_url(cls, url: str) -> StoreKeyStore:
        return cls.from_engine(make_engine(url))

    def lookup(self, api_key: str) -> ApiKeyRecord | None:
        if not api_key or not api_key.startswith(self._repo.KEY_PREFIX):
            return None
        digest = self._repo.hash_key(api_key)
        with self._session() as s:
            found = self._repo.lookup_by_hash(s, digest)
            if found is None or not hmac.compare_digest(found.hash, digest):
                return None
            if found.revoked:
                log.info("api key revoked", extra={"key_prefix": found.prefix, "tenant_id_checked": str(found.tenant_id)})
                return None
            self._repo.touch_last_used(s, found.id)
        return ApiKeyRecord(tenant_id=str(found.tenant_id), scopes=frozenset(found.scopes), name=found.name,
                            created_by=str(found.created_by) if found.created_by else None, key_id=str(found.id),
                            line_ids=None if found.line_ids is None else frozenset(map(str, found.line_ids)))


__all__ = ["StoreKeyStore"]
