"""Shared pieces of the /v1 API: paging, UTC time, auth dependencies and the repository seam.

Rules every /v1 route follows (docs/api/README.md):
  * Cursor paging: ``?limit=`` (1-200, default 50) and ``?cursor=``; the answer is ``{items, next_cursor}``.
  * Times are ISO 8601 UTC with a trailing ``Z``. Query ``from``/``to`` accept the same (an offset is converted).
  * Errors are the platform shape ``{detail, error: {code, message, request_id}}``.
  * v1 only ever grows: fields are added, never renamed, retyped or removed (tests/contracts/test_v1_contract.py).
"""
from __future__ import annotations

import base64
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Annotated, Any, Callable, Generic, Iterator, TypeVar
from uuid import UUID

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel, PlainSerializer, WithJsonSchema

from ...core.auth import Principal
from ...db import tenant_db
from ...deps import require

DEFAULT_LIMIT = 50
MAX_LIMIT = 200


def iso_z(v: datetime) -> str:
    return v.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


#: A timestamp in a v1 response: ISO 8601, UTC, trailing Z.
Ts = Annotated[datetime, PlainSerializer(iso_z, return_type=str, when_used="json"),
               WithJsonSchema({"type": "string", "format": "date-time", "description": "ISO 8601, UTC"})]

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None


LimitQ = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Page size (1-200).")]
CursorQ = Annotated[str | None, Query(description="`next_cursor` of the previous page.")]


def parse_time(value: str | None, field: str) -> datetime | None:
    """ISO 8601 in, aware UTC out. A naive time is read as UTC."""
    if value is None or value == "":
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, f"'{field}' must be an ISO 8601 time, e.g. 2026-01-31T00:00:00Z") from None
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def encode_cursor(kind: str, key: Any, ident: Any) -> str:
    raw = json.dumps([kind, key.isoformat() if hasattr(key, "isoformat") else str(key), str(ident)])
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(kind: str, cursor: str | None) -> tuple[str, str] | None:
    if not cursor:
        return None
    try:
        k, key, ident = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        UUID(ident)
    except Exception:  # noqa: BLE001 - any malformed cursor is the client's mistake
        raise HTTPException(400, "Invalid cursor") from None
    if k != kind:
        raise HTTPException(400, "Invalid cursor")
    return key, ident


# ---- auth ----------------------------------------------------------------------------------------------------

read_scope = Depends(require("plant:read"))
write_scope = Depends(require("plant:write"))


def member(request: Request) -> Principal:
    """Webhook subscriptions are managed by a signed-in tenant member, never by a key (a leaked key must not be able
    to point our deliveries at a new address)."""
    p: Principal = request.state.principal
    if p.kind != "user" or not p.user_id:
        raise HTTPException(403, "Webhooks are managed by a signed-in user, not by an API key")
    try:
        UUID(str(p.tenant_id)), UUID(str(p.user_id))
    except ValueError:
        raise HTTPException(403, "Webhooks are managed by a signed-in tenant member") from None
    return p


# ---- the database seam (tests replace `session_for`) ---------------------------------------------------------

@contextmanager
def _real_session(principal: Principal) -> Iterator[Any]:
    with tenant_db(principal) as s:
        yield s


def session_for(request: Request) -> Callable[[], Any]:
    """Dependency: a callable that opens the caller's tenant session. Overridden in tests."""
    p: Principal = request.state.principal
    return lambda: _real_session(p)


def operation_id(route: Any) -> str:
    """Stable operation ids (`v1_list_stops`): the generated client names its methods after them."""
    return "v1_" + route.name
