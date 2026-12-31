"""Persistent API keys (brief 30): POST/GET/PATCH/DELETE /api-keys, the company's owners and admins (brief 392).

Brief 371: a collector's key names the lines it serves; PATCH changes them. Keys made before serve every line until
a person ties them, with the lines they really sent for in the last 30 days proposed.

Only a signed-in owner or admin (a user principal) manages keys: the store runs these as that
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
from ..core.collector_keys import is_collector_key
from ..core.permissions import is_staff, require_company_admin
from ..core.settings import get_settings

log = logging.getLogger("api.api_keys")

# Scopes a key may carry. `admin` is excluded on purpose: on a service principal it bypasses every
# scope check, so an operator key is provisioned out of band, never minted over HTTP.
GRANTABLE_SCOPES = frozenset({"read", *ROUTE_SCOPES})
MAX_PAGE = 500
MAX_KEY_LINES = 200


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    scopes: list[str] = Field(min_length=1)
    line_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=MAX_KEY_LINES,
                                        description="The lines a collector's key serves; required for one.")


class ApiKeyLines(BaseModel):
    line_ids: list[UUID] = Field(min_length=1, max_length=MAX_KEY_LINES)


class ApiKeyOut(BaseModel):
    id: str
    name: str
    prefix: str
    scopes: list[str]
    created_by: str | None = None
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    collector: bool = False              # only a collector's key can be tied to lines
    line_ids: list[str] | None = None
    opens_every_line: bool = False
    sent_line_ids: list[str] = []        # lines it really sent for in the last 30 days


class ApiKeyCreated(BaseModel):
    key: str = Field(description="The plaintext key. Shown once; store it now.")
    record: ApiKeyOut


class ApiKeyPage(BaseModel):
    items: list[ApiKeyOut]
    next_cursor: str | None = None


class ApiKeyRepo(Protocol):
    def create(self, tenant_id: str, user_id: str, name: str, scopes: list[str],
               line_ids: list[UUID] | None = None) -> tuple[Any, str]: ...
    def get(self, tenant_id: str, user_id: str, key_id: UUID) -> Any: ...
    def set_lines(self, tenant_id: str, user_id: str, key_id: UUID, line_ids: list[UUID]) -> Any: ...
    def sent_lines(self, tenant_id: str, user_id: str, key_ids: list[UUID]) -> dict: ...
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

    def create(self, tenant_id, user_id, name, scopes, line_ids=None):
        from store import api_keys

        return self._run(tenant_id, user_id, lambda s: api_keys.create(s, name, scopes, line_ids))

    def get(self, tenant_id, user_id, key_id):
        from store import api_keys

        return self._run(tenant_id, user_id, lambda s: api_keys.get(s, key_id))

    def set_lines(self, tenant_id, user_id, key_id, line_ids):
        from store import api_keys

        return self._run(tenant_id, user_id, lambda s: api_keys.set_lines(s, key_id, line_ids))

    def sent_lines(self, tenant_id, user_id, key_ids):
        from store import api_keys

        return self._run(tenant_id, user_id, lambda s: api_keys.sent_lines(s, key_ids))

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
            line = (getattr(exc, "details", None) or {}).get("table") == "line"
            raise HTTPException(404, "Line not found" if line else "API key not found") from None
        if code in ("STORE_INVALID_INPUT", "STORE_INVALID_CURSOR"):
            raise HTTPException(422, str(exc)) from None
        raise


def _collector(scopes) -> bool:
    return is_collector_key("service", frozenset(scopes))


def _out(k, sent: dict | None = None) -> ApiKeyOut:
    lines = getattr(k, "line_ids", None)
    collector = _collector(k.scopes)
    return ApiKeyOut(
        collector=collector, line_ids=None if lines is None else [str(x) for x in lines],
        opens_every_line=collector and lines is None and k.revoked_at is None,
        sent_line_ids=[str(x) for x in (sent or {}).get(k.id, ())],
        id=str(k.id), name=k.name, prefix=k.prefix, scopes=list(k.scopes),
        created_by=str(k.created_by) if k.created_by else None, created_at=k.created_at,
        last_used_at=k.last_used_at, revoked_at=k.revoked_at,
    )


router = APIRouter(dependencies=[Depends(require_company_admin())], tags=["api-keys"])


@router.post("/api-keys", response_model=ApiKeyCreated, status_code=201)
def create_api_key(body: ApiKeyCreate, request: Request, repo: ApiKeyRepo = Depends(get_api_key_repo)):
    p = _member(request)
    grantable = GRANTABLE_SCOPES if is_staff(p) else {s for s in GRANTABLE_SCOPES if not s.startswith("oem:")}
    bad = sorted(set(body.scopes) - grantable)
    if bad:
        raise HTTPException(422, f"Unknown or non-grantable scopes: {', '.join(bad)}")
    collector = _collector(body.scopes)
    if collector and not body.line_ids:
        raise HTTPException(422, "Name the line or lines this collector serves")
    if body.line_ids and not collector:
        raise HTTPException(422, "Only a collector's key (ingest:write, jobs:read) can be tied to lines")
    lines = {"line_ids": body.line_ids} if body.line_ids else {}
    record, key = _store_call(lambda: repo.create(p.tenant_id, p.user_id, body.name, sorted(set(body.scopes)), **lines))
    log.info("api key created", extra={"key_id": str(record.id), "key_prefix": record.prefix,
                                       "tenant_id": p.tenant_id})
    return ApiKeyCreated(key=key, record=_out(record))


@router.get("/api-keys", response_model=ApiKeyPage)
def list_api_keys(request: Request, cursor: str | None = None,
                  limit: int = Query(50, ge=1, le=MAX_PAGE),
                  repo: ApiKeyRepo = Depends(get_api_key_repo)):
    p = _member(request)
    page = _store_call(lambda: repo.list(p.tenant_id, p.user_id, cursor, limit))
    ids = [k.id for k in page.items if _collector(k.scopes) and k.revoked_at is None]
    sent = _store_call(lambda: repo.sent_lines(p.tenant_id, p.user_id, ids)) if ids else {}
    return ApiKeyPage(items=[_out(k, sent) for k in page.items], next_cursor=page.next_cursor)


@router.patch("/api-keys/{key_id}", response_model=ApiKeyOut)
def set_api_key_lines(key_id: UUID, body: ApiKeyLines, request: Request,
                      repo: ApiKeyRepo = Depends(get_api_key_repo)):
    """Add lines to a collector's key or take them away. It holds from the next request."""
    p = _member(request)
    if not _collector(_store_call(lambda: repo.get(p.tenant_id, p.user_id, key_id)).scopes):
        raise HTTPException(422, "Only a collector's key (ingest:write, jobs:read) can be tied to lines")
    record = _store_call(lambda: repo.set_lines(p.tenant_id, p.user_id, key_id, body.line_ids))
    log.info("api key lines changed", extra={"key_id": str(record.id), "tenant_id": p.tenant_id})
    return _out(record)


@router.delete("/api-keys/{key_id}", status_code=204)
def revoke_api_key(key_id: UUID, request: Request, repo: ApiKeyRepo = Depends(get_api_key_repo)):
    p = _member(request)
    record = _store_call(lambda: repo.revoke(p.tenant_id, p.user_id, key_id))
    log.info("api key revoked", extra={"key_id": str(record.id), "tenant_id": p.tenant_id})
    return Response(status_code=204)


__all__ = ["router", "get_api_key_repo", "GRANTABLE_SCOPES", "ApiKeyRepo", "StoreApiKeyRepo"]
