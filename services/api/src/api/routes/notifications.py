"""Scheduled reports and notifications (brief 109).

GET    /me/notifications                        my settings: every kind, effective (persona default or chosen)
PUT    /me/notifications                        save my settings (kinds sent are changed; quiet hours and time zone
                                                apply to all)
DELETE /me/notifications                        back to my persona's defaults
GET    /me/inbox                                my in-app notifications, newest first (?unread=true)
POST   /me/inbox/{id}/read                      mark one read
GET    /me/inbox/state                          my Done and Snooze choices on inbox items (brief 258)
PUT    /me/inbox/state                          mark items done, snooze them until a time, or put them back
GET    /notifications/channels                  owner/admin: email (SMTP), Teams, Slack settings; URLs masked
PUT    /notifications/channels/{channel}        owner/admin: save one channel (an SMTP password is never accepted:
                                                give password_env, the env var the worker reads)
DELETE /notifications/channels/{channel}        owner/admin: remove one channel
GET    /notifications/deliveries                owner/admin: the delivery log (sent, failed, held, bundled, pending)
GET    /me/deliveries                           my own rows of the log
POST   /notifications/deliveries/{id}/retry     owner/admin: send a failed delivery again on the next run
PUT    /notifications/channels/{channel}/enabled   owner/admin: turn a saved channel on (only after its test worked)
POST   /notifications/channels/{channel}/test      owner/admin: queue a test message (the worker sends it within a minute)
GET/PUT /notifications/settings                  plant setting: urgent safety items may ignore quiet hours (default off)
GET/PUT /me/notification-modes                   my mode per channel (everything | assigned | digest | off) and my mobile number
GET    /public/unsubscribe?token=                no login: what the link in an email turns off
POST   /public/unsubscribe                       no login: turn that channel off (signed token from the email)

Nothing leaves Racklore until an admin saved a channel, a test message worked and the admin turned it on. SMS is a
provider adapter (Twilio), off by default; its auth token is an environment variable on the worker, never stored here.

Your own settings are a preference: plant:read is enough (like your persona, brief 104). Channels and the log
need plant:write and the owner or admin tenant role (store.notifications checks it; RLS in 0042 again).
Outbound only: the worker sends; nothing here reads a reply or writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import os
from datetime import datetime, time
from typing import Any, Literal, Optional
from uuid import UUID

import store
import store.notification_events as ne  # noqa: F401  (registers the module; store/__init__.py is lead-owned)
import store.notification_rules as R
import store.inbox_state  # noqa: F401  (registers store.inbox_state; store/__init__.py is lead-owned)
import store.notifications  # noqa: F401  (registers store.notifications; store/__init__.py is lead-owned)
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from ..core.rate_limit import InMemoryTokenBucket
from ..db import get_engine, tenant_db
from ..deps import require

router = APIRouter(tags=["notifications"])
public_router = APIRouter(tags=["notifications"])        # no login: the unsubscribe link in an email
_bucket = InMemoryTokenBucket()

Kind = Literal["shift_end", "line_daily", "plant_weekly", "my_work", "alert"]
DeliveryKind = Literal["shift_end", "line_daily", "plant_weekly", "my_work", "alert", "alert_digest", "oem_monthly",
                       "event", "digest", "test"]
Channel = Literal["in_app", "email", "teams", "slack"]
DeliveryChannel = Literal["in_app", "email", "teams", "slack", "sms"]
Mode = Literal["everything", "assigned", "digest", "off"]
SettingsChannel = Literal["email", "teams", "slack", "sms"]
Status = Literal["pending", "sent", "failed", "held", "bundled"]

KIND_INFO: dict[str, dict[str, str]] = {
    "shift_end": {"label": "End-of-shift report", "who": "Line owner and the next shift",
                  "when": "When each shift ends (line calendar)"},
    "line_daily": {"label": "Daily line digest", "who": "Line owner", "when": "Daily at a time you pick"},
    "plant_weekly": {"label": "Weekly plant story", "who": "Manager", "when": "Weekly on a day and time you pick"},
    "my_work": {"label": "My work today", "who": "Maintenance", "when": "Daily, 06:00 by default"},
    "alert": {"label": "Alerts", "who": "Everyone on the line",
              "when": "Immediately: critical fault, service bulletin, spare below minimum"},
}


class PrefIO(BaseModel):
    kind: Kind
    enabled: bool
    channels: list[Channel] = Field(max_length=4)
    schedule: str = Field(min_length=1, max_length=40,
                          description="shift_end | immediate | 'daily HH:MM' | 'weekly mon HH:MM'")


class PrefOut(PrefIO):
    source: Literal["default", "chosen"]
    label: str
    who: str
    when: str


class QuietHours(BaseModel):
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class PrefsOut(BaseModel):
    user_id: UUID
    persona: Literal["engineer", "manager", "maintenance", "quality", "controls"]
    items: list[PrefOut]
    quiet_hours: Optional[QuietHours]
    tz: str
    channels: list[Channel] = ["in_app", "email", "teams", "slack"]


class PrefsIn(BaseModel):
    items: list[PrefIO] = Field(default_factory=list, max_length=5)
    quiet_hours: Optional[QuietHours] = None
    tz: str = Field(default="UTC", min_length=1, max_length=64)


class NotifyChannelOut(BaseModel):
    channel: SettingsChannel
    enabled: bool
    configured: bool
    config: dict[str, Any] = Field(description="email: host, port, sender, username, password_env, starttls; "
                                               "teams/slack: webhook_url (masked) and team_webhooks; "
                                               "sms: provider, account_sid, from_number, auth_token_env")
    updated_at: Optional[datetime]
    tested_at: Optional[datetime] = Field(default=None, description="A test message worked with these settings")
    last_test: Optional[dict[str, Any]] = Field(default=None, description="{ok, error, at} of the latest test")
    live: bool = Field(default=False, description="On and tested: messages really leave Racklore")


class ChannelList(BaseModel):
    items: list[NotifyChannelOut]


class ChannelIn(BaseModel):
    enabled: bool = Field(default=False, description="Honoured only when these exact settings already passed a test; "
                                                     "otherwise saved off (turn on with /enabled after a test)")
    config: dict[str, Any] = Field(description="email: {host, port, sender, username?, password_env?, starttls?}; "
                                               "teams/slack: {webhook_url}")


class EnabledIn(BaseModel):
    enabled: bool


class SettingsOut(BaseModel):
    safety_ignores_quiet: bool = Field(description="Urgent safety items reach people during quiet hours (default off)")


class ModesOut(BaseModel):
    modes: dict[str, Mode] = Field(description="Per channel: in_app, email, sms, teams, slack")
    phone: Optional[str] = Field(description="My mobile number for text messages (E.164, mine alone)")
    labels: dict[str, str]


class ModesIn(BaseModel):
    modes: dict[str, Mode] = Field(default_factory=dict)
    phone: Optional[str] = Field(default=None, max_length=20)


class UnsubscribeIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class UnsubscribeOut(BaseModel):
    channel: Literal["email", "sms", "teams", "slack"]
    done: bool


class FigureOut(BaseModel):
    id: str
    label: str
    text: str
    value: Any = None
    source: str


class DeliveryOut(BaseModel):
    id: UUID
    user_id: Optional[UUID] = Field(description="None: a team channel (Teams/Slack webhook)")
    kind: DeliveryKind
    channel: DeliveryChannel
    subject: str
    body: str
    status: Status
    attempts: int
    retried: bool = Field(default=False, description="Needed more than one try, or is waiting for its next try")
    next_attempt_at: Optional[datetime] = None
    error: Optional[str]
    figures: list[FigureOut]
    summary: list[dict[str, Any]]
    ai_label: Optional[str]
    link: Optional[str]
    created_at: datetime
    sent_at: Optional[datetime]
    read_at: Optional[datetime]


class DeliveryPage(BaseModel):
    items: list[DeliveryOut]
    next_cursor: Optional[str] = None


class InboxOut(BaseModel):
    items: list[DeliveryOut]
    unread: int


def _t(v: str) -> time:
    h, m = v.split(":")
    return time(int(h), int(m))


def prefs_out(p) -> PrefsOut:
    quiet = (QuietHours(start=p.quiet_start.strftime("%H:%M"), end=p.quiet_end.strftime("%H:%M"))
             if p.quiet_start is not None and p.quiet_end is not None else None)
    return PrefsOut(user_id=p.user_id, persona=p.persona, quiet_hours=quiet, tz=p.tz,
                    items=[PrefOut(kind=x.kind, enabled=x.enabled, channels=list(x.channels), schedule=x.schedule,
                                   source=x.source, **KIND_INFO[x.kind]) for x in p.items])


def delivery_out(d) -> DeliveryOut:
    data = d.data or {}
    figs = [FigureOut(**{k: f.get(k) for k in ("id", "label", "text", "value", "source")})
            for f in data.get("figures", []) if isinstance(f, dict)]
    return DeliveryOut(id=d.id, user_id=d.user_id, kind=d.kind, channel=d.channel, subject=d.subject, body=d.body,
                       status=d.status, attempts=d.attempts, error=d.error, figures=figs,
                       retried=(d.attempts or 0) > 1 or (d.status == "pending" and (d.attempts or 0) > 0),
                       next_attempt_at=d.next_attempt_at,
                       summary=[x for x in data.get("summary", []) if isinstance(x, dict)],
                       ai_label=data.get("ai_label"), link=data.get("link"), created_at=d.created_at,
                       sent_at=d.sent_at, read_at=d.read_at)


def channel_out(c) -> NotifyChannelOut:
    return NotifyChannelOut(channel=c.channel, enabled=c.enabled, configured=bool(c.config), config=c.config,
                            updated_at=c.updated_at, tested_at=c.tested_at, last_test=c.last_test or None, live=c.live)


# ---- my settings and inbox ----------------------------------------------------------------------------------

@router.get("/me/notifications", response_model=PrefsOut)
def my_notifications(principal=Depends(require("plant:read"))) -> PrefsOut:
    with tenant_db(principal) as s:
        return prefs_out(store.notifications.get_prefs(s))


@router.put("/me/notifications", response_model=PrefsOut)
def set_my_notifications(body: PrefsIn, principal=Depends(require("plant:read"))) -> PrefsOut:
    n = store.notifications
    items = [n.PrefIn(kind=x.kind, enabled=x.enabled, channels=tuple(x.channels), schedule=x.schedule)
             for x in body.items]
    quiet = (_t(body.quiet_hours.start), _t(body.quiet_hours.end)) if body.quiet_hours else None
    with tenant_db(principal) as s:
        return prefs_out(n.set_prefs(s, s.user_id, items, quiet=quiet, tz=body.tz))


@router.delete("/me/notifications", response_model=PrefsOut)
def reset_my_notifications(principal=Depends(require("plant:read"))) -> PrefsOut:
    with tenant_db(principal) as s:
        return prefs_out(store.notifications.reset_prefs(s, s.user_id))


@router.get("/me/inbox", response_model=InboxOut)
def my_inbox(unread: bool = False, limit: int = Query(50, ge=1, le=200),
             principal=Depends(require("plant:read"))) -> InboxOut:
    with tenant_db(principal) as s:
        items = store.notifications.inbox(s, unread_only=unread, limit=limit)
        unread_n = len(store.notifications.inbox(s, unread_only=True, limit=200))
    return InboxOut(items=[delivery_out(d) for d in items], unread=unread_n)


# ---- done and snooze on inbox items (brief 258) ------------------------------------------------------------------

class InboxEntryIn(BaseModel):
    item_id: str = Field(min_length=1, max_length=200, description="The inbox's own key, e.g. alert:<id>")
    state: Literal["done", "snoozed", "open"] = Field(description="open puts the item back in the inbox")
    until: Optional[datetime] = Field(default=None, description="Required for snoozed; at most 30 days ahead")
    snapshot: Optional[dict[str, Any]] = Field(default=None, description="Short copy of the item for the Done list")


class InboxStateIn(BaseModel):
    entries: list[InboxEntryIn] = Field(min_length=1, max_length=100)


class InboxEntryOut(BaseModel):
    item_id: str
    state: Literal["done", "snoozed"]
    until: Optional[datetime]
    at: datetime
    snapshot: Optional[dict[str, Any]]


class InboxStateOut(BaseModel):
    entries: list[InboxEntryOut]


def _state_out(entries) -> InboxStateOut:
    return InboxStateOut(entries=[InboxEntryOut(item_id=e.item_id, state=e.state, until=e.until, at=e.at,
                                                snapshot=e.snapshot) for e in entries])


@router.get("/me/inbox/state", response_model=InboxStateOut)
def my_inbox_state(principal=Depends(require("plant:read"))) -> InboxStateOut:
    with tenant_db(principal) as s:
        return _state_out(store.inbox_state.list_state(s))


@router.put("/me/inbox/state", response_model=InboxStateOut)
def set_my_inbox_state(body: InboxStateIn, principal=Depends(require("plant:read"))) -> InboxStateOut:
    """Own rows only: Done and Snooze are a personal choice, so plant:read is enough (like your persona)."""
    es = [store.inbox_state.EntryIn(item_id=e.item_id, state=e.state, until=e.until, snapshot=e.snapshot)
          for e in body.entries]
    with tenant_db(principal) as s:
        return _state_out(store.inbox_state.put_state(s, es))


@router.post("/me/inbox/{delivery_id}/read", status_code=204)
def mark_read(delivery_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    with tenant_db(principal) as s:
        store.notifications.mark_read(s, delivery_id)
    return Response(status_code=204)


@router.get("/me/deliveries", response_model=DeliveryPage)
def my_deliveries(cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
                  principal=Depends(require("plant:read"))) -> DeliveryPage:
    with tenant_db(principal) as s:
        page = store.notifications.list_deliveries(s, cursor=cursor, limit=limit, mine=True)
    return DeliveryPage(items=[delivery_out(d) for d in page.items], next_cursor=page.next_cursor)


# ---- admin: channels and the delivery log -------------------------------------------------------------------

@router.get("/notifications/channels", response_model=ChannelList)
def list_channels(principal=Depends(require("plant:write"))) -> ChannelList:
    with tenant_db(principal) as s:
        return ChannelList(items=[channel_out(c) for c in store.notifications.get_channels(s)])


@router.put("/notifications/channels/{channel}", response_model=NotifyChannelOut)
def set_channel(channel: SettingsChannel, body: ChannelIn, principal=Depends(require("plant:write"))) -> NotifyChannelOut:
    with tenant_db(principal) as s:
        return channel_out(store.notifications.set_channel(s, channel, body.config, enabled=body.enabled))


@router.put("/notifications/channels/{channel}/enabled", response_model=NotifyChannelOut)
def enable_channel(channel: SettingsChannel, body: EnabledIn, principal=Depends(require("plant:write"))) -> NotifyChannelOut:
    with tenant_db(principal) as s:
        return channel_out(store.notifications.set_channel_enabled(s, channel, body.enabled))


@router.post("/notifications/channels/{channel}/test", response_model=DeliveryOut, status_code=202)
def test_channel(channel: SettingsChannel, principal=Depends(require("plant:write"))) -> DeliveryOut:
    """Queue one test message on the saved settings. Poll GET /notifications/channels for ``last_test``."""
    with tenant_db(principal) as s:
        return delivery_out(store.notifications.request_test(s, channel))


@router.delete("/notifications/channels/{channel}", status_code=204)
def delete_channel(channel: SettingsChannel, principal=Depends(require("plant:write"))) -> Response:
    with tenant_db(principal) as s:
        store.notifications.delete_channel(s, channel)
    return Response(status_code=204)


@router.get("/notifications/deliveries", response_model=DeliveryPage)
def list_deliveries(cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
                    status: Optional[Status] = None, kind: Optional[DeliveryKind] = None,
                    channel: Optional[Channel] = None, principal=Depends(require("plant:write"))) -> DeliveryPage:
    with tenant_db(principal) as s:
        page = store.notifications.list_deliveries(s, cursor=cursor, limit=limit, status=status, kind=kind,
                                                   channel=channel)
    return DeliveryPage(items=[delivery_out(d) for d in page.items], next_cursor=page.next_cursor)


@router.post("/notifications/deliveries/{delivery_id}/retry", response_model=DeliveryOut)
def retry_delivery(delivery_id: UUID, principal=Depends(require("plant:write"))) -> DeliveryOut:
    with tenant_db(principal) as s:
        return delivery_out(store.notifications.request_retry(s, delivery_id))

# ---- plant setting and my modes (brief 204) -------------------------------------------------------------------

@router.get("/notifications/settings", response_model=SettingsOut)
def get_notification_settings(principal=Depends(require("plant:read"))) -> SettingsOut:
    with tenant_db(principal) as s:
        return SettingsOut(safety_ignores_quiet=ne.get_settings(s).safety_ignores_quiet)


@router.put("/notifications/settings", response_model=SettingsOut)
def set_notification_settings(body: SettingsOut, principal=Depends(require("plant:write"))) -> SettingsOut:
    with tenant_db(principal) as s:
        return SettingsOut(safety_ignores_quiet=ne.set_settings(s, safety_ignores_quiet=body.safety_ignores_quiet)
                           .safety_ignores_quiet)


def _modes_out(m) -> ModesOut:
    return ModesOut(modes=dict(m.modes), phone=m.phone, labels=dict(R.MODE_LABELS))


@router.get("/me/notification-modes", response_model=ModesOut)
def my_modes(principal=Depends(require("plant:read"))) -> ModesOut:
    with tenant_db(principal) as s:
        return _modes_out(ne.get_modes(s))


@router.put("/me/notification-modes", response_model=ModesOut)
def set_my_modes(body: ModesIn, principal=Depends(require("plant:read"))) -> ModesOut:
    with tenant_db(principal) as s:
        return _modes_out(ne.set_modes(s, body.modes, body.phone))


# ---- unsubscribe: no login, a signed token from the email ------------------------------------------------------

def _verify(token: str):
    got = R.verify_unsubscribe(os.environ.get("NOTIFY_SIGNING_KEY", ""), token)
    if got is None or got[2] == "in_app":
        # One answer for forged, cut off or unsigned tokens, so a link cannot be probed.
        raise HTTPException(404, "This link is not valid.")
    return got


def _limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    ok, _ = _bucket.take(f"unsubscribe:{ip}", 30, 30 / 60.0)
    if not ok:
        raise HTTPException(429, "Too many requests. Try again in a minute.")


@public_router.get("/public/unsubscribe", response_model=UnsubscribeOut)
def unsubscribe_preview(token: str, request: Request) -> UnsubscribeOut:
    """What the link would turn off. Changes nothing (mail scanners open links)."""
    _limit(request)
    _, _, channel = _verify(token)
    return UnsubscribeOut(channel=channel, done=False)


@public_router.post("/public/unsubscribe", response_model=UnsubscribeOut)
def unsubscribe(body: UnsubscribeIn, request: Request) -> UnsubscribeOut:
    _limit(request)
    tenant_id, user_id, channel = _verify(body.token)
    with store.service_session(get_engine()) as ss:
        if not ne.unsubscribe(ss, tenant_id, user_id, channel):
            raise HTTPException(404, "This link is not valid.")
    return UnsubscribeOut(channel=channel, done=True)


# Old names, kept for imports (OpenAPI uses the prefixed names).
ChannelOut = NotifyChannelOut
