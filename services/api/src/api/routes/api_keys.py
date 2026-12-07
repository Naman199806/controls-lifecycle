"""Persistent API keys (brief 30): POST/GET/DELETE /api-keys, scope `admin`.

Only a signed-in tenant member (a user principal) manages keys: the store runs these as that
user under RLS, and records who created each key. Key-authenticated (service) principals get
403 even with `admin`, so a leaked key cannot mint more keys. The plaintext key is in the POST
response only; it is never stored or logged.
"""
from __future__ import annotations

import logging
from datetime import datetime
from functools import lru_cache
from typing import Any, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from ..core.auth import ROUTE_SCOPES, Principal
from ..core.settings import get_settings
from ..deps import require

log = logging.getLogger("api.api_keys")

# Scopes a key may carry. `admin` is excluded on purpose: on a service principal it bypasses every
# scope check, so an operator key is provisioned out of band, never minted over HTTP.
GRANTABLE_SCOPES = frozenset({"read", *ROUTE_SCOPES})
MAX_PAGE = 500


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    scopes: list[str] = Field(min_length=1)


class ApiKeyOut(BaseModel):
    id: str
    name: str
    prefix: str
    scopes: list[str]
    created_by: str | None = None
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None


class ApiKeyCreated(BaseModel):
    key: str = Field(description="The plaintext key. Shown once; store it now.")
    record: ApiKeyOut


class ApiKeyPage(BaseModel):
    items: list[ApiKeyOut]
    next_cursor: str | None = None


class ApiKeyRepo(Protocol):
    def create(self, tenant_id: str, user_id: str, name: str, scopes: list[str]) -> tuple[Any, str]: ...
    def list(self, tenant_id: str, user_id: str, cursor: str | None, limit: int) -> Any: ...
    def revoke(self, tenant_id: str, user_id: str, key_id: UUID) -> Any: ...


class StoreApiKeyRepo:
    """store.api_keys, each call in its own tenant session (RLS as the calling user)."""

    def __init__(self, engine):
        self._engine = engine

    def _run(self, tenant_id, user_id, fn):
        from store import tenant_session

        with tenant_session(self._engine, tenant_id, user_id) as s:
            return fn(s)

    def create(self, tenant_id, user_id, name, scopes):
        from store import api_keys

        return self._run(tenant_id, user_id, lambda s: api_keys.create(s, name, scopes))

    def list(self, tenant_id, user_id, cursor, limit):
        from store import api_keys

        return self._run(tenant_id, user_id, lambda s: api_keys.list(s, cursor=cursor, limit=limit))

    def revoke(self, tenant_id, user_id, key_id):
        from store import api_keys

        return self._run(tenant_id, user_id, lambda s: api_keys.revoke(s, key_id))


@lru_cache(maxsize=4)
def _engine_for(url: str):
    from store import make_engine

    return make_engine(url)


def get_api_key_repo() -> ApiKeyRepo:
    url = get_settings().DATABASE_URL
    if not url:
        raise HTTPException(503, "API key storage is not configured")
    return StoreApiKeyRepo(_engine_for(url))


def _member(request: Request) -> Principal:
    p: Principal = request.state.principal
    if p.kind != "user" or not p.user_id:
        raise HTTPException(403, "API keys are managed by a signed-in user, not by a key")
    try:
        UUID(str(p.tenant_id)), UUID(str(p.user_id))
    except ValueError:
        raise HTTPException(403, "API keys are managed by a signed-in tenant member") from None
    return p


def _store_call(fn):
    """Translate store errors (matched by code, store internals stay out of the API layer)."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - re-raised below unless it is a known store error
        code = getattr(exc, "code", None)
        if code == "STORE_NOT_FOUND":
            raise HTTPException(404, "API key not found") from None
        if code in ("STORE_INVALID_INPUT", "STORE_INVALID_CURSOR"):
            raise HTTPException(422, str(exc)) from None
        raise


def _out(k) -> ApiKeyOut:
    return ApiKeyOut(
        id=str(k.id), name=k.name, prefix=k.prefix, scopes=list(k.scopes),
        created_by=str(k.created_by) if k.created_by else None, created_at=k.created_at,
        last_used_at=k.last_used_at, revoked_at=k.revoked_at,
    )


router = APIRouter(dependencies=[Depends(require("admin"))], tags=["api-keys"])


@router.post("/api-keys", response_model=ApiKeyCreated, status_code=201)
def create_api_key(body: ApiKeyCreate, request: Request, repo: ApiKeyRepo = Depends(get_api_key_repo)):
    p = _member(request)
    bad = sorted(set(body.scopes) - GRANTABLE_SCOPES)
    if bad:
        raise HTTPException(422, f"Unknown or non-grantable scopes: {', '.join(bad)}")
    record, key = _store_call(lambda: repo.create(p.tenant_id, p.user_id, body.name, sorted(set(body.scopes))))
    log.info("api key created", extra={"key_id": str(record.id), "key_prefix": record.prefix,
                                       "tenant_id": p.tenant_id})
    return ApiKeyCreated(key=key, record=_out(record))


@router.get("/api-keys", response_model=ApiKeyPage)
def list_api_keys(request: Request, cursor: str | None = None,
                  limit: int = Query(50, ge=1, le=MAX_PAGE),
                  repo: ApiKeyRepo = Depends(get_api_key_repo)):
    p = _member(request)
    page = _store_call(lambda: repo.list(p.tenant_id, p.user_id, cursor, limit))
    return ApiKeyPage(items=[_out(k) for k in page.items], next_cursor=page.next_cursor)


@router.delete("/api-keys/{key_id}", status_code=204)
def revoke_api_key(key_id: UUID, request: Request, repo: ApiKeyRepo = Depends(get_api_key_repo)):
    p = _member(request)
    record = _store_call(lambda: repo.revoke(p.tenant_id, p.user_id, key_id))
    log.info("api key revoked", extra={"key_id": str(record.id), "tenant_id": p.tenant_id})
    return Response(status_code=204)


__all__ = ["router", "get_api_key_repo", "GRANTABLE_SCOPES", "ApiKeyRepo", "StoreApiKeyRepo"]
