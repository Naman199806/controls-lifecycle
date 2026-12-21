"""Outbound webhooks (brief 296): subscriptions, events, deliveries, the delivery log and replay.

Tenant admins manage subscriptions through RLS (``TenantSession``). The dispatcher runs as the service role
(``ServiceSession``): it scans each tenant's own facts for new events, fans them out to matching subscriptions
and records every delivery attempt. The signing secret is returned once, by :func:`create`.

Events are facts we already hold (stops, shift reports, alerts, work orders). Nothing here writes to a plant system.
"""
from __future__ import annotations

import builtins
import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from ._sql import execute, one_or_none, paged_by_id, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

EVENT_TYPES = (
    "stop.started", "stop.ended", "oee.shift_closed", "alert.raised", "work_order.changed", "handover.signed",
)
SECRET_PREFIX = "whsec_"
MAX_SUBSCRIPTIONS = 20
MAX_ATTEMPTS = 6
#: Seconds to wait after failed attempt 1, 2, 3 ... (then the delivery is marked failed; replay restarts it).
BACKOFF_SECONDS = (30, 120, 600, 3600, 21600)
SCAN_OVERLAP = timedelta(minutes=10)
LOG_KEEP = 10

_SUB_COLS = "id, tenant_id, url, events, description, active, created_by, created_at"
_SUB_SELECT = f"select {_SUB_COLS} from webhook_subscription"
_DEL_COLS = ("id, subscription_id, event_id, status, attempts, next_attempt_at, last_status, last_error, log, "
             "created_at, delivered_at")


@dataclass(frozen=True)
class Subscription:
    id: UUID
    tenant_id: UUID
    url: str
    events: tuple[str, ...]
    description: str
    active: bool
    created_by: UUID | None
    created_at: datetime


@dataclass(frozen=True)
class Delivery:
    id: UUID
    subscription_id: UUID
    event_id: UUID
    status: str
    attempts: int
    next_attempt_at: datetime | None
    last_status: int | None
    last_error: str | None
    log: tuple[dict[str, Any], ...]
    created_at: datetime
    delivered_at: datetime | None
    event_type: str | None = None


@dataclass(frozen=True)
class DueDelivery:
    """What the dispatcher needs to send one request."""
    delivery_id: UUID
    tenant_id: UUID
    url: str
    secret: str = field(repr=False)
    event_id: UUID = None  # type: ignore[assignment]
    event_type: str = ""
    occurred_at: datetime = None  # type: ignore[assignment]
    payload: dict[str, Any] = field(default_factory=dict)
    attempts: int = 0


def new_secret() -> str:
    return SECRET_PREFIX + secrets.token_urlsafe(32)


def _sub(r) -> Subscription:
    return Subscription(id=r.id, tenant_id=r.tenant_id, url=r.url, events=tuple(r.events), description=r.description,
                        active=r.active, created_by=r.created_by, created_at=r.created_at)


def _delivery(r) -> Delivery:
    log = r.log if isinstance(r.log, builtins.list) else json.loads(r.log or "[]")
    return Delivery(id=r.id, subscription_id=r.subscription_id, event_id=r.event_id, status=r.status,
                    attempts=r.attempts, next_attempt_at=r.next_attempt_at, last_status=r.last_status,
                    last_error=r.last_error, log=tuple(log), created_at=r.created_at, delivered_at=r.delivered_at,
                    event_type=getattr(r, "event_type", None))


def _events(events: list[str] | tuple[str, ...]) -> list[str]:
    if isinstance(events, str) or not events:
        raise StoreInvalidInput("a subscription needs at least one event", details={"field": "events"})
    clean = sorted(set(events))
    bad = [e for e in clean if e not in EVENT_TYPES]
    if bad:
        raise StoreInvalidInput("unknown event type", details={"field": "events", "invalid": bad,
                                                                "allowed": [*EVENT_TYPES]})
    return clean


# ---- subscriptions (tenant session) ---------------------------------------------------------------------------

def create(s: TenantSession, url: str, events: list[str] | tuple[str, ...], description: str = "") -> tuple[Subscription, str]:
    """Create a subscription. Returns (record, secret); the secret is never readable again."""
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")) or len(url) > 2000:
        raise StoreInvalidInput("url must be an http(s) address", details={"field": "url"})
    clean = _events(events)
    description = (description or "").strip()
    if len(description) > 300:
        raise StoreInvalidInput("description is too long", details={"field": "description", "max": 300})
    n = one_or_none(s, "select count(*) as n from webhook_subscription").n
    if n >= MAX_SUBSCRIPTIONS:
        raise StoreInvalidInput("too many webhook subscriptions", details={"field": "subscriptions", "max": MAX_SUBSCRIPTIONS})
    secret = new_secret()
    r = one_or_none(
        s, "insert into webhook_subscription (id, tenant_id, url, events, secret, description, created_by) "
           f"values (:i, :t, :u, :e, :sec, :d, :by) returning {_SUB_COLS}",
        i=uuid7(), t=s.tenant_id, u=url, e=clean, sec=secret, d=description, by=s.user_id)
    return _sub(r), secret


def get(s: TenantSession, sub_id: UUID) -> Subscription:
    r = one_or_none(s, _SUB_SELECT + " where id = :id", id=sub_id)
    if r is None:
        raise StoreNotFound(f"webhook subscription {sub_id} not found", details={"table": "webhook_subscription", "id": str(sub_id)})
    return _sub(r)


def list(s: TenantSession, cursor: str | None = None, limit: int | None = None) -> Page[Subscription]:  # noqa: A001
    return paged_by_id(s, "webhook_subscription", _SUB_SELECT, [], {}, cursor, limit, _sub)


def set_active(s: TenantSession, sub_id: UUID, active: bool) -> Subscription:
    r = one_or_none(s, f"update webhook_subscription set active = :a where id = :id returning {_SUB_COLS}", a=active, id=sub_id)
    if r is None:
        raise StoreNotFound(f"webhook subscription {sub_id} not found", details={"table": "webhook_subscription", "id": str(sub_id)})
    return _sub(r)


def delete(s: TenantSession, sub_id: UUID) -> None:
    if execute(s, "delete from webhook_subscription where id = :id", id=sub_id) == 0:
        raise StoreNotFound(f"webhook subscription {sub_id} not found", details={"table": "webhook_subscription", "id": str(sub_id)})


# ---- the delivery log (tenant session) ------------------------------------------------------------------------

def list_deliveries(s: TenantSession, subscription_id: UUID | None = None, status: str | None = None,
                    cursor: str | None = None, limit: int | None = None) -> Page[Delivery]:
    where: list[str] = []
    params: dict[str, Any] = {}
    if subscription_id is not None:
        where.append("d.subscription_id = :sub")
        params["sub"] = subscription_id
    if status is not None:
        if status not in ("pending", "delivered", "failed"):
            raise StoreInvalidInput("unknown delivery status", details={"field": "status"})
        where.append("d.status = :st")
        params["st"] = status
    base = ("select d.id, d.subscription_id, d.event_id, d.status, d.attempts, d.next_attempt_at, d.last_status, "
            "d.last_error, d.log, d.created_at, d.delivered_at, "
            "(select e.type from webhook_event e where e.id = d.event_id) as event_type from webhook_delivery d")
    return paged_by_id(s, "webhook_delivery", base, where, params, cursor, limit, _delivery)


def get_delivery(s: TenantSession, delivery_id: UUID) -> Delivery:
    r = one_or_none(s, f"select {_DEL_COLS}, (select e.type from webhook_event e where e.id = event_id) as event_type "
                       "from webhook_delivery where id = :id", id=delivery_id)
    if r is None:
        raise StoreNotFound(f"webhook delivery {delivery_id} not found", details={"table": "webhook_delivery", "id": str(delivery_id)})
    return _delivery(r)


def replay(s: TenantSession, delivery_id: UUID) -> Delivery:
    """Put a delivery back to pending so the dispatcher sends it again now. Attempts and the log are kept."""
    r = one_or_none(s, "update webhook_delivery set status = 'pending', next_attempt_at = now(), delivered_at = null, "
                       f"attempts = 0 where id = :id returning {_DEL_COLS}", id=delivery_id)
    if r is None:
        raise StoreNotFound(f"webhook delivery {delivery_id} not found", details={"table": "webhook_delivery", "id": str(delivery_id)})
    return _delivery(r)


# ---- dispatcher (service session) -----------------------------------------------------------------------------

def tenants_with_subscriptions(s: ServiceSession) -> list[UUID]:
    return [r.tenant_id for r in rows(s, "select distinct tenant_id from webhook_subscription where active")]


# One SELECT per event type: (source_key, occurred_at, payload). `:since` is the scan window start, `:t` the tenant.
_SCANS: dict[str, str] = {
    "stops": (
        "select id::text as key, started_at, ended_at, jsonb_build_object('stop_id', id, 'line_id', line_id, "
        "'machine_id', machine_id, 'started_at', started_at, 'ended_at', ended_at, 'reason_code', reason_code, "
        "'reason_text', reason_text, 'planned', planned, 'duration_seconds', extract(epoch from ended_at - started_at)::int) "
        "as payload from downtime_event where tenant_id = :t and created_at >= :since"),
    "oee.shift_closed": (
        "select id::text as key, created_at as at, jsonb_build_object('report_id', id, 'line_id', line_id, "
        "'shift_name', shift_name, 'shift_day', shift_day, 'start_at', start_at, 'end_at', end_at, "
        "'oee', sections->'numbers'->'oee', 'availability', sections->'numbers'->'availability', "
        "'performance', sections->'numbers'->'performance', 'quality', sections->'numbers'->'quality') as payload "
        "from shift_report where tenant_id = :t and created_at >= :since"),
    "handover.signed": (
        "select id::text as key, signed_at as at, jsonb_build_object('report_id', id, 'line_id', line_id, "
        "'shift_name', shift_name, 'shift_day', shift_day, 'signed_by_name', signed_name, 'signed_at', signed_at) "
        "as payload from shift_report where tenant_id = :t and signed_at is not null and signed_at >= :since"),
    "alert.raised": (
        "select distinct on (event_key) event_key as key, created_at as at, jsonb_build_object('kind', kind, "
        "'line_id', line_id, 'machine_id', machine_id, 'title', title, 'detail', detail, 'rule', rule, "
        "'raised_at', created_at) as payload from alert_event where tenant_id = :t and created_at >= :since "
        "order by event_key, created_at"),
    "work_order.changed": (
        "select id::text || ':' || (case when closed_at is not null then 'closed' else 'open' end) as key, "
        "coalesce(closed_at, created_at) as at, jsonb_build_object('work_order_id', id, 'machine_id', machine_id, "
        "'external_id', external_id, 'wo_type', wo_type, 'status', case when closed_at is not null then 'closed' else 'open' end, "
        "'description', description, 'opened_at', opened_at, 'closed_at', closed_at, 'downtime_minutes', downtime_minutes) "
        "as payload from work_order where tenant_id = :t and (created_at >= :since or closed_at >= :since)"),
}


def _add_event(s: ServiceSession, tenant_id: UUID, type_: str, key: str, at: datetime, payload: Any) -> UUID | None:
    r = one_or_none(
        s, "insert into webhook_event (id, tenant_id, type, source_key, occurred_at, payload) "
           "values (:i, :t, :ty, :k, :at, cast(:p as jsonb)) on conflict (tenant_id, type, source_key) do nothing returning id",
        i=uuid7(), t=tenant_id, ty=type_, k=key, at=at, p=json.dumps(payload, default=str))
    if r is None:
        return None
    execute(s, "insert into webhook_delivery (id, tenant_id, subscription_id, event_id, status, next_attempt_at) "
               "select gen_random_uuid(), tenant_id, id, :e, 'pending', now() from webhook_subscription "
               "where tenant_id = :t and active and :ty = any(events) on conflict do nothing",
            e=r.id, t=tenant_id, ty=type_)
    return r.id


def scan_tenant(s: ServiceSession, tenant_id: UUID) -> int:
    """Turn the tenant's new facts into events and pending deliveries. Idempotent. Returns events created."""
    first = one_or_none(s, "select min(created_at) as at, now() as now from webhook_subscription "
                           "where tenant_id = :t and active", t=tenant_id)
    if first is None or first.at is None:
        return 0
    now: datetime = first.now
    made = 0
    for group, sql in _SCANS.items():
        types = ("stop.started", "stop.ended") if group == "stops" else (group,)
        wm = one_or_none(s, "select watermark from webhook_scan_state where tenant_id = :t and type = :ty",
                         t=tenant_id, ty=group)
        since = (wm.watermark - SCAN_OVERLAP) if wm else first.at
        for r in rows(s, sql, t=tenant_id, since=since):
            if group == "stops":
                made += _add_event(s, tenant_id, "stop.started", r.key, r.started_at, r.payload) is not None
                made += _add_event(s, tenant_id, "stop.ended", r.key, r.ended_at, r.payload) is not None
            else:
                made += _add_event(s, tenant_id, types[0], r.key, r.at, r.payload) is not None
        execute(s, "insert into webhook_scan_state (tenant_id, type, watermark) values (:t, :ty, :w) "
                   "on conflict (tenant_id, type) do update set watermark = excluded.watermark",
                t=tenant_id, ty=group, w=now)
    return made


def claim_due(s: ServiceSession, limit: int = 50, tenant_id: UUID | None = None) -> list[DueDelivery]:
    """Pending deliveries whose time has come, locked for this transaction (skip locked: two dispatchers never clash).
    ``tenant_id`` limits the pass to one tenant (the on-demand dispatch)."""
    got = rows(
        s, "select d.id, d.tenant_id, d.attempts, d.event_id, sub.url, sub.secret, e.type, e.occurred_at, e.payload "
           "from webhook_delivery d join webhook_subscription sub on sub.id = d.subscription_id and sub.active "
           "join webhook_event e on e.id = d.event_id "
           "where d.status = 'pending' and d.next_attempt_at <= now() and (cast(:t as uuid) is null or d.tenant_id = :t) "
           "order by d.next_attempt_at, d.id limit :n for update of d skip locked", n=max(1, min(limit, 500)), t=tenant_id)
    return [DueDelivery(delivery_id=r.id, tenant_id=r.tenant_id, url=r.url, secret=r.secret, event_id=r.event_id,
                        event_type=r.type, occurred_at=r.occurred_at, payload=r.payload, attempts=r.attempts)
            for r in got]


def record_attempt(s: ServiceSession, d: DueDelivery, *, ok: bool, status: int | None, error: str | None,
                   now: datetime | None = None) -> str:
    """Log one attempt. Success -> delivered. Failure -> retry with backoff, or failed after MAX_ATTEMPTS."""
    now = now or datetime.now(timezone.utc)
    attempts = d.attempts + 1
    error = (error or None) and error[:500]
    if ok:
        new, nxt = "delivered", None
    elif attempts >= MAX_ATTEMPTS:
        new, nxt = "failed", None
    else:
        new, nxt = "pending", now + timedelta(seconds=BACKOFF_SECONDS[min(attempts - 1, len(BACKOFF_SECONDS) - 1)])
    entry = {"at": now.isoformat(), "attempt": attempts, "ok": ok, "status": status, "error": error}
    cur = one_or_none(s, "select log from webhook_delivery where id = :id", id=d.delivery_id)
    log = (cur.log if cur and isinstance(cur.log, builtins.list) else [])[-(LOG_KEEP - 1):] + [entry]
    execute(s, "update webhook_delivery set status = :st, attempts = :a, next_attempt_at = :n, last_status = :ls, "
               "last_error = :le, log = cast(:log as jsonb), delivered_at = :dt where id = :id",
            st=new, a=attempts, n=nxt, ls=status, le=error, log=json.dumps(log), dt=now if ok else None, id=d.delivery_id)
    return new


__all__ = [
    "EVENT_TYPES", "BACKOFF_SECONDS", "MAX_ATTEMPTS", "Subscription", "Delivery", "DueDelivery", "create", "get", "list",
    "set_active", "delete", "list_deliveries", "get_delivery", "replay", "tenants_with_subscriptions", "scan_tenant",
    "claim_due", "record_attempt",
]
