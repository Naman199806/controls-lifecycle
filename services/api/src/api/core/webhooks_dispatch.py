"""The webhook dispatcher (brief 296): scan for new events, send what is due, log every attempt.

``run_once(engine)`` is one pass and is safe to run from several processes at once (deliveries are claimed with
``for update skip locked``). The worker calls it on a schedule; ``POST /v1/webhooks/dispatch`` runs one pass on demand.
A delivery is never lost: a failed attempt is retried with backoff (30 s, 2 min, 10 min, 1 h, 6 h), then marked
``failed`` and shown in the delivery log, where an admin can replay it.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from . import webhooks
from .webhooks import Poster

log = logging.getLogger("api.webhooks")


@dataclass(frozen=True)
class PassResult:
    events: int = 0
    sent: int = 0
    delivered: int = 0
    retrying: int = 0
    failed: int = 0


def run_once(engine: Any, *, poster: Poster | None = None, tenant_id: Any = None, limit: int = 100) -> PassResult:
    from store import service_session, webhooks as store_webhooks

    post = poster or webhooks.post
    with service_session(engine) as s:
        tenants = [tenant_id] if tenant_id else store_webhooks.tenants_with_subscriptions(s)
        events = sum(store_webhooks.scan_tenant(s, t) for t in tenants)
    sent = delivered = retrying = failed = 0
    with service_session(engine) as s:
        due = store_webhooks.claim_due(s, limit)
        if tenant_id:
            due = [d for d in due if str(d.tenant_id) == str(tenant_id)]
        for d in due:
            body = webhooks.build_body(event_id=d.event_id, event_type=d.event_type, occurred_at=d.occurred_at,
                                       payload=d.payload)
            res = post(d.url, body, webhooks.headers_for(d.secret, delivery_id=d.delivery_id,
                                                         event_type=d.event_type, body=body))
            state = store_webhooks.record_attempt(s, d, ok=res.ok, status=res.status, error=res.error)
            sent += 1
            delivered += state == "delivered"
            retrying += state == "pending"
            failed += state == "failed"
            log.info("webhook attempt", extra={"delivery_id": str(d.delivery_id), "event": d.event_type,
                                               "ok": res.ok, "status": res.status, "tenant_id": str(d.tenant_id)})
    return PassResult(events, sent, delivered, retrying, failed)
