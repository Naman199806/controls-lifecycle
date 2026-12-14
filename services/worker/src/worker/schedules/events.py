"""Notifications that reach people (brief 204): the sender.

One event (a ticket assigned, an escalation, a line book change) becomes at most one delivery per person per channel:
decided by ``store.notification_rules.decide`` from the person's mode and quiet hours, worded by ``render`` (short,
plain, a link back; a restricted ticket says so and nothing else), recorded once (dedupe key), then sent with retry
and backoff and a rate limit per channel. A channel that is not live (off, or never tested) is never used: nothing
leaves Racklore until an admin turned it on and a test message worked. A failed delivery stays in the log for the
admin page; it is never silently dropped.

Teams/Slack messages go to the team's own webhook when the plant saved one, else the plant default.
Outbound only; nothing here reads a reply or writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace
from datetime import datetime, timedelta
from typing import Any, Optional, Sequence
from uuid import UUID

from store import notification_rules as R
from store.notification_events import Modes
from store.notifications import DeliveryIn

from .channels import OutMessage, SendError
from .timing import in_quiet

log = logging.getLogger("worker.notify")
EVENT_KINDS = ("event", "digest", "test")


def unsubscribe_link(t: Any, tenant_id: UUID, user_id: UUID, channel: str = "email") -> Optional[str]:
    if not t.signing_key:
        return None
    token = R.sign_unsubscribe(t.signing_key, tenant_id, user_id, channel)
    return f"{t.app_url.rstrip('/')}/unsubscribe?token={token}"


def _headers(unsub: Optional[str]) -> tuple[tuple[str, str], ...]:
    return (("List-Unsubscribe", f"<{unsub}>"),) if unsub else ()


def team_webhook(cfg: dict[str, Any], team_id: Optional[Any]) -> Optional[str]:
    if team_id is None:
        return None
    for x in cfg.get("team_webhooks") or []:
        if str(x.get("team_id")) == str(team_id):
            return str(x.get("webhook_url"))
    return None


# ---- sending one delivery -----------------------------------------------------------------------------------

def attempt(t: Any, d: Any, *, to: Optional[str], cfg: Optional[dict[str, Any]], unsub: Optional[str] = None,
            webhook_url: Optional[str] = None, count_rate: bool = True) -> tuple[str, Optional[str]]:
    """One try at sending delivery ``d``. Records the outcome and returns (status, error): sent, failed, or pending
    (a retry is booked with backoff, or the channel was busy and it waits). Never raises."""
    ch = d.channel
    problem = None
    if cfg is None:
        problem = f"{ch} is off or has not passed its test"
    elif ch in ("email", "sms") and not to:
        problem = "no email address for this member" if ch == "email" else "no mobile number for this member"
    if problem:
        t.repo.finish(d.id, "failed", attempts=d.attempts, error=problem)
        t.stats["failed"] += 1
        return "failed", problem
    if count_rate and ch in R.RATE_LIMITS:
        limit, window = R.RATE_LIMITS[ch]
        if t.events.sent_count_since(ch, t.now - window) >= limit:
            t.repo.finish(d.id, "pending", attempts=d.attempts, next_attempt_at=t.now + window)
            t.stats["rate_limited"] += 1
            return "pending", None
    msg = OutMessage(channel=ch, subject=d.subject, text=d.body, to=to, headers=_headers(unsub),
                     webhook_url=webhook_url)
    n = (d.attempts or 0) + 1
    try:
        t.sink_factory(ch, cfg).send(msg)
    except SendError as e:
        err = str(e)[:500]
    except Exception as e:  # noqa: BLE001 - a broken channel never stops the tick
        err = f"{ch}: {type(e).__name__}"
    else:
        t.repo.finish(d.id, "sent", attempts=n)
        t.stats["sent"] += 1
        return "sent", None
    if n >= R.MAX_ATTEMPTS or d.kind == "test":
        t.repo.finish(d.id, "failed", attempts=n, error=err)
        t.stats["failed"] += 1
        log.warning("notification_failed", extra={"fields": {"kind": d.kind, "channel": ch, "error": err}})
        return "failed", err
    t.repo.finish(d.id, "pending", attempts=n, error=err, next_attempt_at=t.now + R.backoff(n))
    t.stats["retry_booked"] += 1
    return "pending", err


def _address(channel: str, recipient: Any, modes: Modes) -> Optional[str]:
    return modes.phone if channel == "sms" else (recipient.email if channel == "email" else None)


def _record_and_send(t: Any, *, kind: str, ev_key: str, channel: str, user_id: Optional[UUID], subject: str, body: str,
                     data: dict[str, Any], status: str, to: Optional[str], cfg: Optional[dict[str, Any]],
                     unsub: Optional[str] = None, webhook_url: Optional[str] = None) -> Optional[str]:
    claim_as = status if status in ("held", "sent") else "pending"
    d = DeliveryIn(kind=kind, channel=channel, dedupe_key=ev_key[:300], subject=subject[:300], body=body,
                   data=data, user_id=user_id, tenant_id=t.tenant_id, status=claim_as)
    did = t.repo.claim(d)
    if did is None:
        t.stats["duplicate"] += 1
        return None
    if claim_as == "held":
        t.stats["held"] += 1
        return "held"
    if claim_as == "sent":
        t.stats["sent"] += 1
        return "sent"
    row = SimpleNamespace(id=did, channel=channel, subject=subject, body=body, attempts=0, kind=kind)
    return attempt(t, row, to=to, cfg=cfg, unsub=unsub, webhook_url=webhook_url)[0]


# ---- events -> deliveries -----------------------------------------------------------------------------------

def process_events(t: Any, recipients: Sequence[Any]) -> None:
    modes = t.events.modes()
    settings = t.events.settings()
    live = t.configs()
    by_user = {r.user_id: r for r in recipients}
    for ev in t.events.open_events():
        for uid in ev.people():
            r = by_user.get(uid)
            if r is None:
                continue
            m = modes.get(uid) or Modes()
            quiet = in_quiet(t.now, r.prefs.quiet_start, r.prefs.quiet_end, r.prefs.tz)
            for ch in R.PERSONAL_CHANNELS:
                if ch != "in_app" and ch not in live:
                    continue                               # not turned on and tested: nothing leaves Racklore
                dec = R.decide(ev, uid, ch, R.mode_for(m.modes, ch), quiet=quiet,
                               safety_ignores_quiet=settings.safety_ignores_quiet)
                if dec.action in ("skip", "digest"):
                    continue
                unsub = unsubscribe_link(t, t.tenant_id, uid, ch) if ch == "email" else None
                subject, body = R.render(ev, ch, uid, t.app_url, unsub)
                data = {"event_id": str(ev.id), "event_type": ev.event_type, "link": ev.link, "restricted": ev.restricted,
                        **({"held_reason": dec.reason} if dec.action == "hold" else {})}
                to = _address(ch, r, m)
                status = "sent" if ch == "in_app" else ("held" if dec.action == "hold" else "pending")
                _record_and_send(t, kind="event", ev_key=f"event:{ev.id}:{uid}:{ch}", channel=ch, user_id=uid,
                                 subject=subject, body=body, data=data, status=status, to=to, cfg=live.get(ch),
                                 unsub=unsub)
        _team_post(t, ev, live)
        t.events.mark_processed(ev.id)
        t.stats["events"] += 1


def _team_post(t: Any, ev: Any, live: dict[str, dict[str, Any]]) -> None:
    """A restricted ticket is never posted to a chat; everything else posts once per team channel."""
    if ev.restricted or ev.event_type not in R.TEAM_EVENTS:
        return
    for ch in R.TEAM_CHANNELS:
        cfg = live.get(ch)
        if cfg is None:
            continue
        subject, body = R.render(ev, ch, None, t.app_url)
        _record_and_send(t, kind="event", ev_key=f"event:{ev.id}:team:{ch}", channel=ch, user_id=None, subject=subject,
                         body=body, data={"event_id": str(ev.id), "event_type": ev.event_type, "link": ev.link},
                         status="pending", to=None, cfg=cfg, webhook_url=team_webhook(cfg, ev.team_id))


# ---- retries, tests and held messages -----------------------------------------------------------------------

def send_due(t: Any, recipients: Sequence[Any]) -> None:
    """Pending event, digest and test deliveries whose time has come (new retries, tests, admin retries)."""
    modes = t.events.modes()
    by_user = {r.user_id: r for r in recipients}
    live = t.configs()
    for d in t.events.due(t.now):
        r = by_user.get(d.user_id)
        m = modes.get(d.user_id) or Modes()
        if d.kind == "test":
            _send_test(t, d, r, m)
            continue
        cfg = live.get(d.channel)
        to = _address(d.channel, r, m) if r else None
        unsub = unsubscribe_link(t, t.tenant_id, d.user_id, "email") if d.channel == "email" and d.user_id else None
        attempt(t, d, to=to, cfg=cfg, unsub=unsub, webhook_url=_row_webhook(d, cfg))


def _row_webhook(d: Any, cfg: Optional[dict[str, Any]]) -> Optional[str]:
    return team_webhook(cfg, (d.data or {}).get("team_id")) if cfg else None


def _send_test(t: Any, d: Any, r: Any, m: Modes) -> None:
    """A test message: one try, on the saved settings (the channel may still be off). Success marks it tested."""
    cfg = t.events.saved_channel_config(d.channel)
    to = _address(d.channel, r, m) if r else None
    if cfg is None:
        t.repo.finish(d.id, "failed", attempts=d.attempts, error=f"{d.channel} settings were removed")
        t.events.record_test(d.channel, False, f"{d.channel} settings were removed")
        return
    status, err = attempt(t, d, to=to, cfg=cfg, count_rate=False)
    if status == "failed" and d.channel == "sms" and not to:
        err = "add your mobile number in your notification settings first"
        t.repo.finish(d.id, "failed", attempts=d.attempts, error=err)
    t.events.record_test(d.channel, status == "sent", None if status == "sent" else (err or "the test message could not be sent"))


def flush_held_events(t: Any, recipients: Sequence[Any]) -> None:
    """Held (quiet hours) event and digest messages: queue them again once quiet hours are over."""
    for r in recipients:
        held = [d for d in t.repo.with_status("held", user_id=r.user_id) if d.kind in ("event", "digest")]
        if not held or in_quiet(t.now, r.prefs.quiet_start, r.prefs.quiet_end, r.prefs.tz):
            continue
        for d in held:
            t.repo.finish(d.id, "pending", attempts=d.attempts, next_attempt_at=t.now)
            t.stats["released"] += 1


def run_queue(t: Any) -> dict[str, int]:
    """The fast path, run every minute: new events, released held messages, retries and test messages. Does nothing
    (and reads no recipients) when there is nothing to do."""
    if not t.events.open_events() and not t.events.due(t.now) and not t.repo.with_status("held"):
        return {}
    recipients = t.repo.recipients()
    for step in (process_events, flush_held_events, send_due):
        try:
            step(t, recipients)
        except Exception as e:  # noqa: BLE001 - one failing step never stops the others
            t.stats[f"error_{step.__name__}"] += 1
            log.warning("notification_queue_step_failed", extra={"fields": {"step": step.__name__,
                                                                            "error_class": type(e).__name__}})
    return dict(t.stats)


__all__ = ["EVENT_KINDS", "run_queue", "attempt", "flush_held_events", "process_events", "send_due", "team_webhook",
           "unsubscribe_link"]
