"""Audit middleware (brief 101): one audit event per mutating request.

Records who (tenant, user, principal kind), what (method + route template, e.g. ``POST /lines/{line_id}/loto``),
which target (the last path parameter, plus line/machine ids when the route names them), the response status
and the request id. Never a request body, query string, header or token: nothing that can hold a secret.

Reads, the public lookup, collector ingest (high volume, machine-generated) and health/metrics are skipped.
Writing happens after the response is sent, in a worker thread; a failing sink logs a warning and never
changes the response. Row-level changes are captured separately by the database trigger (db/migrations/0035).

Wire it inside the request-id middleware: ``app.add_middleware(AuditMiddleware)`` before
``RequestIdMiddleware`` is added (see the brief-101 integration notes). The request id is read from the
request-id context, or else from the response's X-Request-ID header when this middleware is outermost.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field, replace
from typing import Any, Protocol
from uuid import UUID

from anyio import to_thread

from .audit_context import clean_summary, client_detail
from .request_id import get_request_id

log = logging.getLogger("api.audit")

MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})
SKIP_PREFIXES = ("/health", "/ready", "/metrics", "/public/", "/collector/", "/hmi/view", "/ingest")
_MAX_ROUTE = 300
#: "I'm on it" (brief 344) says who is helping now and is never counted or listed per person, so it leaves no row here.
NOT_AUDITED = frozenset({"/machines/{machine_id}/on-it", "/machines/{machine_id}/on-it/release"})
_ID = re.compile(r"^[A-Za-z0-9._:-]{1,100}$")


@dataclass(frozen=True)
class AuditEvent:
    tenant_id: str
    user_id: str | None
    principal_kind: str
    method: str
    route: str
    action: str
    status_code: int
    request_id: str | None
    target_table: str | None
    target_id: str | None
    line_id: str | None
    machine_id: str | None
    # Brief 206: ip, device type and an optional before/after summary. Never a body, header or token.
    detail: dict[str, Any] = field(default_factory=dict)


class AuditSink(Protocol):
    def write(self, event: AuditEvent) -> None: ...


class MemoryAuditSink:
    """For tests."""

    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    def write(self, event: AuditEvent) -> None:
        self.events.append(event)


class LogAuditSink:
    """A JSON log line per event (the access log pipeline keeps it). Used when there is no database."""

    def write(self, event: AuditEvent) -> None:
        log.info("audit", extra={k: v for k, v in event.__dict__.items() if k != "tenant_id"} | {
            "audit_tenant_id": event.tenant_id})


def _uuid(v: str | None) -> UUID | None:
    try:
        return UUID(str(v)) if v else None
    except ValueError:
        return None


class StoreAuditSink:
    """Appends to audit_log through store.audit as the acting user (RLS: own tenant, own user id).

    Principals that cannot act in the database (dev principal, ownerless keys) fall back to the log sink."""

    def __init__(self, engine) -> None:
        self.engine = engine
        self.fallback = LogAuditSink()

    def write(self, event: AuditEvent) -> None:
        tid, uid = _uuid(event.tenant_id), _uuid(event.user_id)
        if tid is None or uid is None:
            self.fallback.write(event)
            return
        from store import audit, tenant_session

        with tenant_session(self.engine, tid, uid) as s:
            audit.record(s, event.action, source="api", method=event.method, route=event.route,
                         status_code=event.status_code, request_id=event.request_id,
                         target_table=event.target_table, target_id=event.target_id,
                         line_id=_uuid(event.line_id), machine_id=_uuid(event.machine_id),
                         detail={"principal": event.principal_kind, **event.detail})


def default_sink() -> AuditSink:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return LogAuditSink()
    from ..db import _engine_for

    return StoreAuditSink(_engine_for(url))


def _segment_before(route: str, param: str) -> str | None:
    parts = [p for p in route.split("/") if p]
    for i, p in enumerate(parts):
        if p == "{" + param + "}" and i > 0 and not parts[i - 1].startswith("{"):
            return parts[i - 1][:64]
    return None


def audit_event_for(*, method: str, route: str, path_params: dict[str, Any], status_code: int,
                    request_id: str | None, principal) -> AuditEvent | None:
    """Pure: the event for one finished request, or None when nobody is authenticated."""
    if principal is None:
        return None
    route = route[:_MAX_ROUTE]
    params = {k: str(v) for k, v in path_params.items() if _ID.fullmatch(str(v))}
    target_table = target_id = None
    names = re.findall(r"\{([^}:]+)", route)
    if names and names[-1] in params:
        target_id = params[names[-1]]
        target_table = _segment_before(route, names[-1])
    line_id = params.get("line_id") or (params.get("id") if route.startswith("/lines/{id}") else None)
    machine_id = params.get("machine_id") or (params.get("id") if route.startswith("/machines/{id}") else None)
    return AuditEvent(
        tenant_id=str(principal.tenant_id), user_id=None if principal.user_id is None else str(principal.user_id),
        principal_kind=principal.kind, method=method, route=route, action=f"{method} {route}"[:120],
        status_code=status_code, request_id=request_id, target_table=target_table, target_id=target_id,
        line_id=line_id, machine_id=machine_id)


class AuditMiddleware:
    """Pure ASGI. ``sink`` defaults to the database (DATABASE_URL) or the log."""

    def __init__(self, app, sink: AuditSink | None = None):
        self.app = app
        self._sink = sink

    @property
    def sink(self) -> AuditSink:
        if self._sink is None:
            self._sink = default_sink()
        return self._sink

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in MUTATING \
                or scope.get("path", "").startswith(SKIP_PREFIXES):
            return await self.app(scope, receive, send)
        seen: dict[str, Any] = {"rid": get_request_id()}   # set when RequestIdMiddleware is outside us

        async def capture(message):
            if message["type"] == "http.response.start":
                seen["status"] = message["status"]
                for k, v in message.get("headers", []):
                    if k.lower() == b"x-request-id":
                        seen["rid"] = v.decode("latin-1")
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            await self._record(scope, seen)

    async def _record(self, scope, seen: dict[str, Any]) -> None:
        try:
            route = scope.get("route")
            template = getattr(route, "path", None)
            if template is None or template in NOT_AUDITED:
                return                                  # no route matched (404 on an unknown path), or see above
            principal = (scope.get("state") or {}).get("principal")
            event = audit_event_for(method=scope["method"], route=template,
                                    path_params=scope.get("path_params") or {},
                                    status_code=int(seen.get("status", 500)), request_id=seen.get("rid"),
                                    principal=principal)
            if event is not None:
                noted = (scope.get("state") or {}).get("audit_detail") or {}
                event = replace(event, detail={**client_detail(scope), **clean_summary(noted)})
                await to_thread.run_sync(self.sink.write, event)
        except Exception as e:  # noqa: BLE001 - auditing never changes the response
            log.warning("audit write failed", extra={"error_type": type(e).__name__})


__all__ = ["AuditEvent", "AuditMiddleware", "AuditSink", "LogAuditSink", "MemoryAuditSink", "StoreAuditSink",
           "audit_event_for", "default_sink"]
