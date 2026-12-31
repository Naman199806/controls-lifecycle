"""Webhook subscriptions, the delivery log and replay (brief 296). The company's owners and admins (brief 392), signed in (never a key).

POST   /v1/webhooks                      subscribe; the signing secret is in this response only
GET    /v1/webhooks                      list subscriptions (no secrets)
PATCH  /v1/webhooks/{id}                 pause / resume
DELETE /v1/webhooks/{id}                 remove (its delivery log goes with it)
GET    /v1/webhooks/events               the event types you can subscribe to
GET    /v1/webhooks/deliveries           the delivery log (status, attempts, every attempt's answer)
POST   /v1/webhooks/deliveries/{id}/replay   send that delivery again (same id, same body)
POST   /v1/webhooks/dispatch             run one scan-and-send pass now (the worker does this on a schedule)
"""
from __future__ import annotations

import logging
from typing import Annotated, Any, Callable, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ...core import webhooks as hooks
from ...core.permissions import require_company_admin
from ...core.settings import get_settings
from ...core.webhooks_dispatch import run_once
from ... import db
from .common import CursorQ, LimitQ, Page, member, operation_id
from .schemas import (V1DeliveryOut, V1DispatchOut, V1EventTypeOut, V1WebhookCreated, V1WebhookIn, V1WebhookOut, V1WebhookPatch)

log = logging.getLogger("api.v1.webhooks")
router = APIRouter(prefix="/v1/webhooks", tags=["v1-webhooks"], dependencies=[Depends(require_company_admin())],
                   generate_unique_id_function=operation_id)

EVENT_DOCS = {
    "stop.started": "A stop (downtime event) began. Sent when the stop is recorded, with its real start time.",
    "stop.ended": "A stop ended. Carries duration and reason.",
    "oee.shift_closed": "A shift report was built: OEE, availability, performance and quality for the shift.",
    "alert.raised": "An alert fired on a line (line down, OEE below target, ...). One event per alert, not per recipient.",
    "work_order.changed": "A work order was opened or closed.",
    "handover.signed": "A shift handover was signed by the outgoing lead.",
}


def _tenant_session(request: Request):
    """Dependency: opens the member's tenant session. Overridden in tests."""
    p = member(request)
    return lambda: db.tenant_db(p)


Session = Annotated[Callable[[], Any], Depends(_tenant_session)]


def _allow_private() -> bool:
    return get_settings().APP_ENV in ("dev", "test")


def _hook(sub) -> dict[str, Any]:
    return dict(id=sub.id, url=sub.url, events=list(sub.events), description=sub.description, active=sub.active,
                created_at=sub.created_at)


def _delivery(d) -> dict[str, Any]:
    return dict(id=d.id, webhook_id=d.subscription_id, event_id=d.event_id, event_type=d.event_type, status=d.status,
                attempts=d.attempts, next_attempt_at=d.next_attempt_at, last_status=d.last_status,
                last_error=d.last_error, created_at=d.created_at, delivered_at=d.delivered_at, log=list(d.log))


def _store(fn):
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - mapped below unless unknown
        code = getattr(exc, "code", None)
        if code == "STORE_NOT_FOUND":
            raise HTTPException(404, "Not found") from None
        if code in ("STORE_INVALID_INPUT", "STORE_INVALID_CURSOR"):
            raise HTTPException(422 if code == "STORE_INVALID_INPUT" else 400, str(exc)) from None
        raise


@router.get("/events", response_model=list[V1EventTypeOut], summary="Event types you can subscribe to")
def event_types():
    from store import webhooks as w

    return [{"type": t, "description": EVENT_DOCS[t]} for t in w.EVENT_TYPES]


@router.post("", response_model=V1WebhookCreated, status_code=201, summary="Subscribe to events")
def create_webhook(body: V1WebhookIn, session: Session):
    from store import webhooks as w

    try:
        hooks.check_target(body.url, allow_private=_allow_private())
    except hooks.UnsafeTarget as exc:
        raise HTTPException(422, str(exc)) from None

    def run():
        with session() as s:
            return w.create(s, body.url, body.events, body.description)

    sub, secret = _store(run)
    log.info("webhook created", extra={"webhook_id": str(sub.id), "tenant_id": str(sub.tenant_id)})
    return {"webhook": _hook(sub), "secret": secret}


@router.get("", response_model=Page[V1WebhookOut], summary="List subscriptions")
def list_webhooks(session: Session, cursor: CursorQ = None, limit: LimitQ = 50):
    from store import webhooks as w

    def run():
        with session() as s:
            return w.list(s, cursor, limit)

    page = _store(run)
    return {"items": [_hook(x) for x in page.items], "next_cursor": page.next_cursor}


@router.patch("/{webhook_id}", response_model=V1WebhookOut, summary="Pause or resume a subscription")
def patch_webhook(webhook_id: UUID, body: V1WebhookPatch, session: Session):
    from store import webhooks as w

    def run():
        with session() as s:
            return w.set_active(s, webhook_id, body.active)

    return _hook(_store(run))


@router.delete("/{webhook_id}", status_code=204, summary="Delete a subscription")
def delete_webhook(webhook_id: UUID, session: Session):
    from store import webhooks as w

    def run():
        with session() as s:
            w.delete(s, webhook_id)

    _store(run)
    return Response(status_code=204)


@router.get("/deliveries", response_model=Page[V1DeliveryOut], summary="The delivery log")
def list_deliveries(session: Session, webhook_id: Optional[UUID] = None,
                    status: Optional[str] = None, cursor: CursorQ = None, limit: LimitQ = 50):
    from store import webhooks as w

    def run():
        with session() as s:
            return w.list_deliveries(s, webhook_id, status, cursor, limit)

    page = _store(run)
    return {"items": [_delivery(d) for d in page.items], "next_cursor": page.next_cursor}


@router.post("/deliveries/{delivery_id}/replay", response_model=V1DeliveryOut, summary="Replay a delivery",
             description="Sends the same event again with the same delivery id; the receiver should treat it as a repeat.")
def replay_delivery(delivery_id: UUID, session: Session):
    from store import webhooks as w

    def run():
        with session() as s:
            return w.replay(s, delivery_id)

    return _delivery(_store(run))


@router.post("/dispatch", response_model=V1DispatchOut, summary="Scan for new events and send what is due, now")
def dispatch_now(request: Request):
    p = member(request)
    res = run_once(db.get_engine(), poster=_poster(), tenant_id=p.tenant_id)
    return res.__dict__


def _poster():
    allow = _allow_private()
    return lambda url, body, headers: hooks.post(url, body, headers, allow_private=allow)
