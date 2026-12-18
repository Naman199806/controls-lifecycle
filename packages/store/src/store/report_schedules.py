"""Report subscriptions, plant defaults and the send log (brief 244). Tables (0244): report_subscription, report_default,
report_send.

A person subscribes to a pack on a channel (email PDF, Teams, Slack) and picks the day, local time and time zone. Pause
and unsubscribe work from the message itself through a signed link (no login). A plant admin sets default subscriptions
per role (a department key, or ``*`` for everyone); the worker turns a default into subscriptions for people who have no
row yet, and never for someone who unsubscribed. The send log says what was sent, to whom, and whether it was delivered;
a failed send can be retried. Nothing here holds report content. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, time
from typing import Any, Optional, Sequence
from uuid import UUID

from . import audit
from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreNotFound
from .notifications import Schedule, check_tz
from .permissions import require_admin
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

PACK_KEYS = ("line_owner_weekly", "department_weekly", "plant_monthly", "pilot_weekly")
MONTHLY = ("plant_monthly",)
CHANNELS = ("email", "teams", "slack")
STATUSES = ("active", "paused", "unsubscribed")
ACTIONS = ("pause", "unsubscribe")
DEFAULT_TIME = time(7, 0)
MAX_LIST = 200
MAX_ATTEMPTS = 3


def _bad(field_name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name})


# ---- pure: checks and timing -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class SubscriptionIn:
    pack_key: str
    channel: str = "email"
    weekday: Optional[int] = None
    month_day: Optional[int] = None
    send_at: time = DEFAULT_TIME
    tz: str = "UTC"


def check_subscription(i: SubscriptionIn) -> SubscriptionIn:
    """A weekly pack needs a weekday (Monday if none), a monthly one a day of the month 1-28 (the 1st if none)."""
    if i.pack_key not in PACK_KEYS:
        raise _bad("pack_key", f"pack_key must be one of {list(PACK_KEYS)}")
    if i.channel not in CHANNELS:
        raise _bad("channel", f"channel must be one of {list(CHANNELS)}")
    if i.pack_key in MONTHLY:
        day = 1 if i.month_day is None else int(i.month_day)
        if not 1 <= day <= 28:
            raise _bad("month_day", "day of the month must be 1 to 28")
        return SubscriptionIn(i.pack_key, i.channel, None, day, i.send_at, check_tz(i.tz))
    wd = 0 if i.weekday is None else int(i.weekday)
    if not 0 <= wd <= 6:
        raise _bad("weekday", "weekday must be 0 (Monday) to 6 (Sunday)")
    return SubscriptionIn(i.pack_key, i.channel, wd, None, i.send_at, check_tz(i.tz))


def schedule_of(pack_key: str, weekday: Optional[int], month_day: Optional[int], send_at: time) -> Schedule:
    """The timing object ``worker.schedules.timing.due`` reads."""
    if pack_key in MONTHLY:
        return Schedule(every="monthly", at=send_at, day=month_day or 1)
    return Schedule(every="weekly", at=send_at, weekday=0 if weekday is None else weekday)


# ---- links in the message (no login) -----------------------------------------------------------------------------------

def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


_MAC = 16


def sign_link(secret: str, tenant_id: UUID, subscription_id: UUID, action: str) -> str:
    """A token for the pause or unsubscribe link: version 2, tenant, subscription, action and a 16-byte HMAC. No expiry: an
    old email still unsubscribes. It cannot be read as a notification token (different version byte and length)."""
    if not secret:
        raise ValueError("a signing secret is required")
    if action not in ACTIONS:
        raise ValueError("unknown action")
    msg = b"\x02" + tenant_id.bytes + subscription_id.bytes + bytes([ACTIONS.index(action)])
    return _b64(msg + hmac.new(secret.encode(), msg, hashlib.sha256).digest()[:_MAC])


def verify_link(secret: str, token: str) -> Optional[tuple[UUID, UUID, str]]:
    """(tenant id, subscription id, action), or None for a token that is forged, cut off or not ours."""
    try:
        raw = _unb64(token)
        msg, mac = raw[:-_MAC], raw[-_MAC:]
        if not secret or len(msg) != 34 or msg[0] != 2:
            return None
        if not hmac.compare_digest(hmac.new(secret.encode(), msg, hashlib.sha256).digest()[:_MAC], mac):
            return None
        return UUID(bytes=msg[1:17]), UUID(bytes=msg[17:33]), ACTIONS[msg[33]]
    except (ValueError, TypeError, IndexError):
        return None


# ---- subscriptions (the caller's own) ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class Subscription:
    id: UUID
    user_id: UUID
    pack_key: str
    channel: str
    weekday: Optional[int]
    month_day: Optional[int]
    send_at: time
    tz: str
    status: str
    source: str

    @property
    def schedule(self) -> Schedule:
        return schedule_of(self.pack_key, self.weekday, self.month_day, self.send_at)


_SUB = "id, user_id, pack_key, channel, weekday, month_day, send_at, tz, status, source"


def _sub(r: Any) -> Subscription:
    return Subscription(r.id, r.user_id, r.pack_key, r.channel, r.weekday, r.month_day, r.send_at, r.tz, r.status, r.source)


def my_subscriptions(s: TenantSession) -> list[Subscription]:
    return [_sub(r) for r in rows(s, f"select {_SUB} from report_subscription where tenant_id = :t and user_id = :u "
                                     "order by pack_key, channel limit :n", t=s.tenant_id, u=s.user_id, n=MAX_LIST)]


def subscribe(s: TenantSession, i: SubscriptionIn) -> Subscription:
    """Subscribe, or change a subscription (and turn it back on if it was paused or unsubscribed)."""
    i = check_subscription(i)
    r = one_or_none(
        s, "insert into report_subscription (id, tenant_id, user_id, pack_key, channel, weekday, month_day, send_at, tz) "
           "values (:id, :t, :u, :p, :c, :w, :m, :a, :z) on conflict (tenant_id, user_id, pack_key, channel) do update set "
           "weekday = excluded.weekday, month_day = excluded.month_day, send_at = excluded.send_at, tz = excluded.tz, "
           f"status = 'active', source = 'self', updated_at = now() returning {_SUB}",
        id=uuid7(), t=s.tenant_id, u=s.user_id, p=i.pack_key, c=i.channel, w=i.weekday, m=i.month_day, a=i.send_at, z=i.tz)
    return _sub(r)


def set_status(s: TenantSession, subscription_id: UUID, status: str) -> Subscription:
    """Pause, resume or unsubscribe one of the caller's own subscriptions."""
    if status not in STATUSES:
        raise _bad("status", f"status must be one of {list(STATUSES)}")
    r = one_or_none(s, f"update report_subscription set status = :st, updated_at = now() where id = :id and tenant_id = :t "
                       f"and user_id = :u returning {_SUB}", st=status, id=subscription_id, t=s.tenant_id, u=s.user_id)
    if r is None:
        raise StoreNotFound("subscription not found", details={"table": "report_subscription", "id": str(subscription_id)})
    return _sub(r)


# ---- defaults per role (admins) -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Default:
    id: UUID
    role_key: str
    pack_key: str
    channel: str
    weekday: Optional[int]
    month_day: Optional[int]
    send_at: time


_DEF = "id, role_key, pack_key, channel, weekday, month_day, send_at"


def _default(r: Any) -> Default:
    return Default(r.id, r.role_key, r.pack_key, r.channel, r.weekday, r.month_day, r.send_at)


def list_defaults(s: TenantSession) -> list[Default]:
    return [_default(r) for r in rows(s, f"select {_DEF} from report_default where tenant_id = :t order by role_key, pack_key, "
                                         "channel limit :n", t=s.tenant_id, n=MAX_LIST)]


def set_default(s: TenantSession, role_key: str, i: SubscriptionIn) -> Default:
    require_admin(s, "set default report subscriptions")
    from .org import DEPARTMENT_KEYS

    if role_key != "*" and role_key not in DEPARTMENT_KEYS:
        raise _bad("role_key", f"role must be * or one of {list(DEPARTMENT_KEYS)}")
    i = check_subscription(i)
    r = one_or_none(
        s, "insert into report_default (id, tenant_id, role_key, pack_key, channel, weekday, month_day, send_at, created_by) "
           "values (:id, :t, :r, :p, :c, :w, :m, :a, :u) on conflict (tenant_id, role_key, pack_key, channel) do update set "
           f"weekday = excluded.weekday, month_day = excluded.month_day, send_at = excluded.send_at returning {_DEF}",
        id=uuid7(), t=s.tenant_id, r=role_key, p=i.pack_key, c=i.channel, w=i.weekday, m=i.month_day, a=i.send_at, u=s.user_id)
    audit.record(s, "report_default.set", source="app", target_table="report_default", target_id=str(r.id),
                 detail={"role": role_key, "pack": i.pack_key, "channel": i.channel})
    return _default(r)


def delete_default(s: TenantSession, default_id: UUID) -> None:
    require_admin(s, "remove default report subscriptions")
    r = one_or_none(s, "delete from report_default where id = :id and tenant_id = :t returning role_key, pack_key, channel",
                    id=default_id, t=s.tenant_id)
    if r is None:
        raise StoreNotFound("default not found", details={"table": "report_default", "id": str(default_id)})
    audit.record(s, "report_default.delete", source="app", target_table="report_default", target_id=str(default_id),
                 detail={"role": r.role_key, "pack": r.pack_key, "channel": r.channel})


# ---- the send log ---------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Send:
    id: UUID
    user_id: UUID
    pack_key: str
    channel: str
    period_key: str
    status: str
    attempts: int
    error: Optional[str]
    subject: str
    size_bytes: Optional[int]
    scheduled_for: datetime
    sent_at: Optional[datetime]


_SEND = "id, user_id, pack_key, channel, period_key, status, attempts, error, subject, size_bytes, scheduled_for, sent_at"


def _send(r: Any) -> Send:
    return Send(r.id, r.user_id, r.pack_key, r.channel, r.period_key, r.status, r.attempts, r.error, r.subject, r.size_bytes,
                r.scheduled_for, r.sent_at)


def _is_admin(s: TenantSession) -> bool:
    return bool(one_or_none(s, "select cast(:t as uuid) in (select my_admin_tenant_ids()) as ok", t=s.tenant_id).ok)


def list_sends(s: TenantSession, *, limit: int = 50, everyone: bool = False) -> list[Send]:
    """The last sends: the caller's own, or (admins, ``everyone``) the whole company's."""
    n = max(1, min(int(limit), MAX_LIST))
    if everyone:
        require_admin(s, "see everyone's report sends")
        return [_send(r) for r in rows(s, f"select {_SEND} from report_send where tenant_id = :t order by created_at desc, id desc "
                                          "limit :n", t=s.tenant_id, n=n)]
    return [_send(r) for r in rows(s, f"select {_SEND} from report_send where tenant_id = :t and user_id = :u "
                                      "order by created_at desc, id desc limit :n", t=s.tenant_id, u=s.user_id, n=n)]


def request_retry(s: TenantSession, send_id: UUID) -> Send:
    """Queue a failed send again (the worker sends it on its next tick). Its owner or an admin may; only failed sends."""
    r = one_or_none(s, f"select {_SEND} from report_send where id = :id and tenant_id = :t", id=send_id, t=s.tenant_id)
    if r is None or (r.user_id != s.user_id and not _is_admin(s)):
        raise StoreNotFound("send not found", details={"table": "report_send", "id": str(send_id)})
    if r.status != "failed":
        raise _bad("status", "only a failed send can be retried")
    got = one_or_none(s, f"update report_send set status = 'pending', attempts = 0, error = null, updated_at = now() "
                         f"where id = :id returning {_SEND}", id=send_id)
    audit.record(s, "report_send.retry", source="app", target_table="report_send", target_id=str(send_id),
                 detail={"pack": r.pack_key, "channel": r.channel})
    return _send(got)


# ---- the worker (service role) ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Due:
    """An active subscription with what the worker needs to send to its person."""
    subscription: Subscription
    tenant_id: UUID


def active(ss: ServiceSession, tenant_id: UUID | str) -> list[Subscription]:
    return [_sub(r) for r in rows(ss, f"select {_SUB} from report_subscription where tenant_id = :t and status = 'active' "
                                      "order by id limit 20000", t=UUID(str(tenant_id)))]


def live_channels(ss: ServiceSession, tenant_id: UUID | str) -> set[str]:
    """Which channels a plant admin turned on and tested (names only: members may know a channel is on, never its settings)."""
    from .notifications import channel_configs

    return set(channel_configs(ss, tenant_id))


def subscription_by_id(ss: ServiceSession, tenant_id: UUID | str, subscription_id: UUID) -> Optional[Subscription]:
    r = one_or_none(ss, f"select {_SUB} from report_subscription where id = :id and tenant_id = :t", id=subscription_id,
                    t=UUID(str(tenant_id)))
    return None if r is None else _sub(r)


def all_defaults(ss: ServiceSession, tenant_id: UUID | str) -> list[Default]:
    return [_default(r) for r in rows(ss, f"select {_DEF} from report_default where tenant_id = :t order by id limit :n",
                                      t=UUID(str(tenant_id)), n=MAX_LIST)]


def apply_defaults(ss: ServiceSession, tenant_id: UUID | str, people: Sequence[tuple[UUID, Optional[str], str]]) -> int:
    """Subscribe people to what their role's defaults say. ``people`` is (user id, department key, time zone). A person who
    already has a row for that pack and channel (active, paused or unsubscribed) is left alone. Returns how many were added."""
    t = UUID(str(tenant_id))
    defaults = all_defaults(ss, t)
    if not defaults:
        return 0
    added = 0
    for user_id, dept, tz in people:
        zone = check_tz(tz or "UTC")
        for d in defaults:
            if d.role_key not in ("*", dept):
                continue
            r = one_or_none(
                ss, "insert into report_subscription (id, tenant_id, user_id, pack_key, channel, weekday, month_day, send_at, tz, "
                    "source) values (:id, :t, :u, :p, :c, :w, :m, :a, :z, 'default') on conflict (tenant_id, user_id, pack_key, "
                    "channel) do nothing returning id", id=uuid7(), t=t, u=user_id, p=d.pack_key, c=d.channel, w=d.weekday,
                m=d.month_day, a=d.send_at, z=zone)
            added += r is not None
    return added


def claim_send(ss: ServiceSession, tenant_id: UUID | str, sub: Subscription, period_key: str, scheduled_for: datetime) -> Optional[UUID]:
    """Record that this person's pack for this period is due. None when it already was (a repeated or overlapping tick)."""
    r = one_or_none(
        ss, "insert into report_send (id, tenant_id, subscription_id, user_id, pack_key, channel, period_key, scheduled_for) "
            "values (:id, :t, :s, :u, :p, :c, :k, :at) on conflict (tenant_id, user_id, pack_key, channel, period_key) do nothing "
            "returning id", id=uuid7(), t=UUID(str(tenant_id)), s=sub.id, u=sub.user_id, p=sub.pack_key, c=sub.channel,
        k=period_key, at=scheduled_for)
    return r.id if r else None


@dataclass(frozen=True)
class Pending:
    id: UUID
    subscription_id: Optional[UUID]
    user_id: UUID
    pack_key: str
    channel: str
    period_key: str
    attempts: int
    scheduled_for: datetime


def pending(ss: ServiceSession, tenant_id: UUID | str, *, limit: int = 200) -> list[Pending]:
    return [Pending(r.id, r.subscription_id, r.user_id, r.pack_key, r.channel, r.period_key, r.attempts, r.scheduled_for) for r in rows(
        ss, "select id, subscription_id, user_id, pack_key, channel, period_key, attempts, scheduled_for from report_send "
            "where tenant_id = :t and status = 'pending' order by scheduled_for, id limit :n", t=UUID(str(tenant_id)),
        n=max(1, min(int(limit), MAX_LIST)))]


def finish_send(ss: ServiceSession, send_id: UUID, status: str, *, attempts: int, subject: str = "", error: Optional[str] = None,
                size_bytes: Optional[int] = None) -> None:
    if status not in ("sent", "failed", "pending"):
        raise _bad("status", "a send ends sent or failed (or goes back to pending)")
    execute(ss, "update report_send set status = :st, attempts = :a, error = :e, subject = case when :sub <> '' then :sub "
                "else subject end, size_bytes = coalesce(:b, size_bytes), sent_at = case when :st = 'sent' then now() else sent_at "
                "end, updated_at = now() where id = :id", st=status, a=max(0, min(int(attempts), 100)),
            e=(error or None) and error[:500], sub=subject[:300], b=size_bytes, id=send_id)


def apply_link(ss: ServiceSession, tenant_id: UUID, subscription_id: UUID, action: str) -> Optional[Subscription]:
    """The pause or unsubscribe link in a message. None when the subscription is gone (the link is then not valid)."""
    if action not in ACTIONS:
        raise _bad("action", f"action must be one of {list(ACTIONS)}")
    r = one_or_none(ss, f"update report_subscription set status = :st, updated_at = now() where id = :id and tenant_id = :t "
                        f"returning {_SUB}", st="paused" if action == "pause" else "unsubscribed", id=subscription_id, t=tenant_id)
    return None if r is None else _sub(r)


__all__ = ["ACTIONS", "CHANNELS", "Default", "Due", "PACK_KEYS", "Pending", "Send", "Subscription", "SubscriptionIn", "active",
           "all_defaults", "apply_defaults", "apply_link", "check_subscription", "claim_send", "delete_default", "finish_send",
           "list_defaults", "list_sends", "live_channels", "my_subscriptions", "pending", "request_retry", "schedule_of", "set_default",
           "set_status", "sign_link", "subscribe", "subscription_by_id", "verify_link"]
