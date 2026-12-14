"""Scheduled reports and notifications (brief 109): preferences, channel settings, the delivery log, and the
window readers the worker's schedules count from.

* ``notification_pref``: what a member changed from their persona's defaults (brief 104). No row = default.
  ``get_prefs`` always returns every kind, effective (row, else the persona default).
* ``notification_channel``: per tenant outbound settings (owners/admins). email = SMTP host/port/sender; the
  password is never stored, only the name of the env var the worker reads. teams/slack = incoming-webhook URL,
  https on the vendor's own webhook hosts only (the worker posts there; no other host is reachable).
* ``notification_delivery``: the delivery log and the in-app inbox. ``claim`` inserts once per ``dedupe_key``
  (a retried job never sends twice); ``finish`` records sent/failed/held/bundled.
* Window readers (incidents, voice entries, work due, critical faults, spares below minimum, bulletins) read
  other modules' tables. Every count is a plain SQL count: the numbers in a report come from here and from
  ``rules``, never from a model.

Outbound only: nothing reads a reply back. Read-only toward the plant: nothing writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import urlsplit
from uuid import UUID

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import ServiceSession, TenantSession
from .tenants import MANAGER_ROLES, TenantForbidden
from .walkdowns import uuid7

UTC = timezone.utc

KINDS = ("shift_end", "line_daily", "plant_weekly", "my_work", "alert")          # a member's preferences
DELIVERY_KINDS = KINDS + ("alert_digest", "oem_monthly", "event", "digest", "test")
CHANNELS = ("in_app", "email", "teams", "slack")      # what a schedule preference may name
DELIVERY_CHANNELS = CHANNELS + ("sms",)
SETTINGS_CHANNELS = ("email", "teams", "slack", "sms")
STATUSES = ("pending", "sent", "failed", "held", "bundled")
ALERT_TYPES = ("critical_fault", "bulletin", "spare_below_min")
PERSONAS = ("engineer", "manager", "maintenance", "quality", "controls")
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
OEM_MONTHLY_SCHEDULE = "monthly 1 08:00"

# The vendor hosts an incoming webhook may point at. Anything else is refused: the worker must never be
# turned into a way to reach internal hosts.
WEBHOOK_HOSTS = {
    "teams": (".webhook.office.com", ".logic.azure.com", ".environment.api.powerplatform.com"),
    "slack": ("hooks.slack.com",),
}
SMS_PROVIDERS = ("twilio",)          # the provider adapters; each posts to its own fixed host
MAX_TEAM_WEBHOOKS = 50
MAX_LIST = 500
MAX_TEXT = 20000
MAX_SUBJECT = 300


def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


# ---- schedules (pure) ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Schedule:
    every: str                         # shift_end | immediate | daily | weekly | monthly
    at: Optional[time] = None          # local time of day (daily/weekly/monthly)
    weekday: Optional[int] = None      # 0 = Monday (weekly)
    day: Optional[int] = None          # day of month 1-28 (monthly)

    def text(self) -> str:
        if self.every in ("shift_end", "immediate"):
            return self.every
        hm = self.at.strftime("%H:%M") if self.at else "00:00"
        if self.every == "weekly":
            return f"weekly {WEEKDAYS[self.weekday or 0]} {hm}"
        if self.every == "monthly":
            return f"monthly {self.day} {hm}"
        return f"daily {hm}"


_SCHEDULES_FOR = {"shift_end": ("shift_end",), "alert": ("immediate",), "line_daily": ("daily",),
                  "my_work": ("daily",), "plant_weekly": ("weekly",), "oem_monthly": ("monthly",)}
_HM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _hm(v: str, field_name: str) -> time:
    m = _HM.match(v or "")
    if not m:
        raise _bad(field_name, "time must be HH:MM (24 h)")
    return time(int(m.group(1)), int(m.group(2)))


def parse_schedule(kind: str, text: str) -> Schedule:
    """``shift_end`` | ``immediate`` | ``daily HH:MM`` | ``weekly mon HH:MM`` | ``monthly D HH:MM`` (D 1-28),
    checked against what the kind allows."""
    parts = (text or "").strip().lower().split()
    if not parts:
        raise _bad("schedule", "schedule is required")
    allowed = _SCHEDULES_FOR.get(kind)
    if allowed is None:
        raise _bad("kind", f"kind must be one of {list(DELIVERY_KINDS)}", allowed=list(DELIVERY_KINDS))
    every = parts[0]
    if every not in allowed:
        raise _bad("schedule", f"{kind} runs {' or '.join(allowed)}", allowed=list(allowed))
    if every in ("shift_end", "immediate"):
        if len(parts) != 1:
            raise _bad("schedule", f"{every} takes no time")
        return Schedule(every=every)
    if every == "daily" and len(parts) == 2:
        return Schedule(every="daily", at=_hm(parts[1], "schedule"))
    if every == "weekly" and len(parts) == 3 and parts[1] in WEEKDAYS:
        return Schedule(every="weekly", weekday=WEEKDAYS.index(parts[1]), at=_hm(parts[2], "schedule"))
    if every == "monthly" and len(parts) == 3 and parts[1].isdigit() and 1 <= int(parts[1]) <= 28:
        return Schedule(every="monthly", day=int(parts[1]), at=_hm(parts[2], "schedule"))
    raise _bad("schedule", "use 'daily HH:MM', 'weekly mon HH:MM' or 'monthly D HH:MM' (D 1-28)")


def check_tz(tz: str) -> str:
    from zoneinfo import ZoneInfo

    tz = (tz or "").strip()
    if tz.upper() in ("UTC", "ETC/UTC"):
        return "UTC"
    try:
        ZoneInfo(tz)
    except Exception:  # noqa: BLE001 - unknown key, bad path, missing tzdata
        raise _bad("tz", f"unknown time zone {tz!r}: use an IANA name like Europe/Berlin") from None
    return tz


def check_channels(channels: Sequence[str]) -> tuple[str, ...]:
    out = tuple(dict.fromkeys(channels))
    bad = [c for c in out if c not in CHANNELS]
    if bad:
        raise _bad("channels", f"channels must be among {list(CHANNELS)}", allowed=list(CHANNELS))
    return out


# ---- preferences --------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Pref:
    kind: str
    enabled: bool
    channels: tuple[str, ...]
    schedule: str
    source: str = "default"            # default (persona) | chosen (a row exists)


@dataclass(frozen=True)
class PrefIn:
    kind: str
    enabled: bool
    channels: tuple[str, ...]
    schedule: str


@dataclass(frozen=True)
class Prefs:
    user_id: UUID
    persona: str
    items: tuple[Pref, ...]
    quiet_start: Optional[time] = None
    quiet_end: Optional[time] = None
    tz: str = "UTC"

    def get(self, kind: str) -> Pref:
        return next(p for p in self.items if p.kind == kind)


def _p(kind: str, enabled: bool, channels: tuple[str, ...], schedule: str) -> Pref:
    return Pref(kind=kind, enabled=enabled, channels=channels, schedule=schedule)


# Defaults per persona (brief 104). Engineer = line owner: the end-of-shift report and a daily digest of their
# lines. Manager: the weekly plant story. Maintenance: "my work today" at 06:00 and the end-of-shift report (they
# are the next shift). Everyone gets alerts in the app. Team channels (Teams/Slack) are opt-in.
DEFAULTS: dict[str, tuple[Pref, ...]] = {
    "engineer": (_p("shift_end", True, ("in_app", "email"), "shift_end"),
                 _p("line_daily", True, ("in_app", "email"), "daily 18:00"),
                 _p("plant_weekly", False, ("email",), "weekly mon 07:00"),
                 _p("my_work", False, ("in_app",), "daily 06:00"),
                 _p("alert", True, ("in_app", "email"), "immediate")),
    "manager": (_p("shift_end", False, ("in_app",), "shift_end"),
                _p("line_daily", False, ("in_app",), "daily 18:00"),
                _p("plant_weekly", True, ("in_app", "email"), "weekly mon 07:00"),
                _p("my_work", False, ("in_app",), "daily 06:00"),
                _p("alert", True, ("in_app",), "immediate")),
    "maintenance": (_p("shift_end", True, ("in_app",), "shift_end"),
                    _p("line_daily", False, ("in_app",), "daily 18:00"),
                    _p("plant_weekly", False, ("email",), "weekly mon 07:00"),
                    _p("my_work", True, ("in_app", "email"), "daily 06:00"),
                    _p("alert", True, ("in_app", "email"), "immediate")),
    "quality": (_p("shift_end", True, ("in_app", "email"), "shift_end"),
                _p("line_daily", True, ("in_app",), "daily 18:00"),
                _p("plant_weekly", False, ("email",), "weekly mon 07:00"),
                _p("my_work", True, ("in_app",), "daily 06:00"),
                _p("alert", True, ("in_app", "email"), "immediate")),
    "controls": (_p("shift_end", True, ("in_app",), "shift_end"),
                 _p("line_daily", False, ("in_app",), "daily 18:00"),
                 _p("plant_weekly", False, ("email",), "weekly mon 07:00"),
                 _p("my_work", True, ("in_app", "email"), "daily 06:00"),
                 _p("alert", True, ("in_app", "email"), "immediate")),
}


def default_prefs(persona: str) -> tuple[Pref, ...]:
    return DEFAULTS.get(persona, DEFAULTS["engineer"])


def check_pref(p: PrefIn) -> PrefIn:
    if p.kind not in KINDS:
        raise _bad("kind", f"kind must be one of {list(KINDS)}", allowed=list(KINDS))
    sched = parse_schedule(p.kind, p.schedule)
    return PrefIn(kind=p.kind, enabled=bool(p.enabled), channels=check_channels(p.channels), schedule=sched.text())


def effective_prefs(user_id: UUID, persona: str, saved: Sequence[Any]) -> Prefs:
    """Persona defaults overlaid with the member's saved rows (``kind, enabled, channels, schedule,
    quiet_start, quiet_end, tz``). Pure."""
    by_kind = {r.kind: r for r in saved}
    items = []
    for d in default_prefs(persona):
        r = by_kind.get(d.kind)
        items.append(d if r is None else Pref(kind=d.kind, enabled=r.enabled, channels=tuple(r.channels or ()),
                                              schedule=r.schedule, source="chosen"))
    first = next(iter(saved), None)
    return Prefs(user_id=user_id, persona=persona, items=tuple(items),
                 quiet_start=first.quiet_start if first else None, quiet_end=first.quiet_end if first else None,
                 tz=first.tz if first else "UTC")


_PREF_COLS = "kind, enabled, channels, schedule, quiet_start, quiet_end, tz"


def _role_of(s: TenantSession, user_id: UUID) -> Optional[str]:
    r = one_or_none(s, "select role from tenant_member where tenant_id = :t and user_id = :u",
                    t=s.tenant_id, u=user_id)
    return r.role if r else None


def _require_admin(s: TenantSession, action: str) -> None:
    if _role_of(s, s.user_id) not in MANAGER_ROLES:
        raise TenantForbidden(f"only an owner or admin can {action}", details={"action": action})


def _persona(s: TenantSession, user_id: UUID) -> str:
    from . import personas

    return personas.get_profile(s, user_id).persona       # StoreNotFound when not a member


def get_prefs(s: TenantSession, user_id: Optional[UUID] = None) -> Prefs:
    """Every kind for a member (default: the caller), effective. Another member's needs owner/admin."""
    uid = user_id or s.user_id
    if uid != s.user_id:
        _require_admin(s, "read another member's notification settings")
    persona = _persona(s, uid)
    saved = rows(s, f"select {_PREF_COLS} from notification_pref where tenant_id = :t and user_id = :u",
                 t=s.tenant_id, u=uid)
    return effective_prefs(uid, persona, saved)


def set_prefs(s: TenantSession, user_id: UUID, items: Sequence[PrefIn], *,
              quiet: Optional[tuple[time, time]] = None, tz: str = "UTC") -> Prefs:
    """Save a member's settings. Kinds not in ``items`` keep their current value; every kind is written so the
    quiet hours and time zone apply to all of them. Your own, or anyone's as owner/admin."""
    if user_id != s.user_id:
        _require_admin(s, "change another member's notification settings")
    tz = check_tz(tz)
    if quiet is not None and quiet[0] == quiet[1]:
        raise _bad("quiet_hours", "quiet hours must start and end at different times")
    given = {}
    for p in items:
        p = check_pref(p)
        given[p.kind] = p
    cur = get_prefs(s, user_id)
    qs, qe = quiet if quiet else (None, None)
    for d in cur.items:
        p = given.get(d.kind) or PrefIn(kind=d.kind, enabled=d.enabled, channels=d.channels, schedule=d.schedule)
        execute(s, "insert into notification_pref (tenant_id, user_id, kind, enabled, channels, schedule, quiet_start, "
                   "quiet_end, tz, updated_by) values (:t, :u, :k, :e, :c, :sc, :qs, :qe, :tz, :by) "
                   "on conflict (tenant_id, user_id, kind) do update set enabled = excluded.enabled, "
                   "channels = excluded.channels, schedule = excluded.schedule, quiet_start = excluded.quiet_start, "
                   "quiet_end = excluded.quiet_end, tz = excluded.tz, updated_by = excluded.updated_by, "
                   "updated_at = now()",
                t=s.tenant_id, u=user_id, k=p.kind, e=p.enabled, c=list(p.channels), sc=p.schedule, qs=qs, qe=qe,
                tz=tz, by=s.user_id)
    return get_prefs(s, user_id)


def reset_prefs(s: TenantSession, user_id: UUID) -> Prefs:
    """Back to the persona defaults."""
    if user_id != s.user_id:
        _require_admin(s, "reset another member's notification settings")
    _persona(s, user_id)
    execute(s, "delete from notification_pref where tenant_id = :t and user_id = :u", t=s.tenant_id, u=user_id)
    return get_prefs(s, user_id)


# ---- channel settings ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ChannelSettings:
    channel: str
    enabled: bool
    config: dict[str, Any]
    updated_at: Optional[datetime] = None
    tested_at: Optional[datetime] = None          # a test message succeeded with these settings
    last_test: dict[str, Any] = field(default_factory=dict)      # {"at", "ok", "error"} of the latest test

    @property
    def live(self) -> bool:
        """Messages really leave Racklore only when an admin turned it on and a test succeeded."""
        return self.enabled and self.tested_at is not None


def mask_url(url: str) -> str:
    """https://host/…last6: enough to recognise it, never enough to post to it."""
    if not url:
        return ""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.hostname}/…{url[-6:]}"


def check_channel_config(channel: str, config: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalise one channel's settings."""
    if channel not in SETTINGS_CHANNELS:
        raise _bad("channel", f"channel must be one of {list(SETTINGS_CHANNELS)}", allowed=list(SETTINGS_CHANNELS))
    for secret in ("password", "api_key", "auth_token", "token", "secret"):
        if secret in config:
            raise _bad(f"config.{secret}", "secrets are never stored: set password_env (email) or auth_token_env (sms) "
                                           "to the name of the environment variable the worker reads it from")
    if channel == "sms":
        provider = str(config.get("provider") or "twilio").strip().lower()
        sid = str(config.get("account_sid") or "").strip()
        sender = str(config.get("from_number") or "").strip()
        env = str(config.get("auth_token_env") or "").strip()
        if provider not in SMS_PROVIDERS:
            raise _bad("config.provider", f"provider must be one of {list(SMS_PROVIDERS)}")
        if not re.match(r"^[A-Za-z0-9]{8,64}$", sid):
            raise _bad("config.account_sid", "account_sid is required")
        if not re.match(r"^\+[0-9]{7,15}$", sender):
            raise _bad("config.from_number", "from_number must look like +15551234567")
        if not re.match(r"^[A-Z][A-Z0-9_]{1,63}$", env):
            raise _bad("config.auth_token_env", "auth_token_env must be an environment variable name like SMS_AUTH_TOKEN")
        return {"provider": provider, "account_sid": sid, "from_number": sender, "auth_token_env": env}
    if channel == "email":
        host = str(config.get("host") or "").strip()
        sender = str(config.get("sender") or "").strip()
        if not host or len(host) > 255 or not re.match(r"^[A-Za-z0-9.-]+$", host):
            raise _bad("config.host", "SMTP host is required (a host name)")
        try:
            port = int(config.get("port", 587))
        except (TypeError, ValueError):
            raise _bad("config.port", "port must be a number") from None
        if not 1 <= port <= 65535:
            raise _bad("config.port", "port must be 1-65535")
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", sender) or len(sender) > 254:
            raise _bad("config.sender", "sender must be an email address")
        user = str(config.get("username") or "").strip()[:254] or None
        penv = str(config.get("password_env") or "").strip() or None
        if penv and not re.match(r"^[A-Z][A-Z0-9_]{1,63}$", penv):
            raise _bad("config.password_env", "password_env must be an environment variable name like SMTP_PASSWORD")
        return {"host": host, "port": port, "sender": sender, "username": user, "password_env": penv,
                "starttls": bool(config.get("starttls", True))}
    out = {"webhook_url": _check_webhook(channel, str(config.get("webhook_url") or ""), "config.webhook_url")}
    teams = config.get("team_webhooks") or []
    if not isinstance(teams, (list, tuple)) or len(teams) > MAX_TEAM_WEBHOOKS:
        raise _bad("config.team_webhooks", f"team_webhooks is a list of at most {MAX_TEAM_WEBHOOKS} entries")
    clean_teams, seen = [], set()
    for i, t in enumerate(teams):
        try:
            tid = str(UUID(str((t or {}).get("team_id"))))
        except (ValueError, AttributeError):
            raise _bad(f"config.team_webhooks[{i}].team_id", "team_id must be a team id") from None
        if tid in seen:
            raise _bad(f"config.team_webhooks[{i}].team_id", "each team appears once")
        seen.add(tid)
        clean_teams.append({"team_id": tid, "webhook_url": _check_webhook(
            channel, str(t.get("webhook_url") or ""), f"config.team_webhooks[{i}].webhook_url")})
    if clean_teams:
        out["team_webhooks"] = clean_teams
    return out


def _check_webhook(channel: str, url: str, field_name: str) -> str:
    url = url.strip()
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or len(url) > 1000 or parts.username or parts.port not in (None, 443):
        raise _bad(field_name, "webhook_url must be an https URL")
    if not any(host.endswith(h) if h.startswith(".") else host == h for h in WEBHOOK_HOSTS[channel]):
        raise _bad(field_name, f"{channel} webhooks must point at {', '.join(h.lstrip('.') for h in WEBHOOK_HOSTS[channel])}",
                   allowed=list(WEBHOOK_HOSTS[channel]))
    return url


def _masked(channel: str, config: Mapping[str, Any]) -> dict[str, Any]:
    if channel in ("email", "sms"):
        return dict(config)
    out: dict[str, Any] = {"webhook_url": mask_url(str(config.get("webhook_url") or ""))}
    if config.get("team_webhooks"):
        out["team_webhooks"] = [{"team_id": t["team_id"], "webhook_url": mask_url(str(t.get("webhook_url") or ""))}
                                for t in config["team_webhooks"]]
    return out


def get_channels(s: TenantSession) -> list[ChannelSettings]:
    """Owner/admin: every channel, configured or not, with webhook URLs masked."""
    _require_admin(s, "read notification channels")
    have = {r.channel: r for r in rows(s, "select channel, enabled, config, updated_at, tested_at, last_test "
                                          "from notification_channel where tenant_id = :t", t=s.tenant_id)}
    out = []
    for c in SETTINGS_CHANNELS:
        r = have.get(c)
        out.append(ChannelSettings(channel=c, enabled=bool(r.enabled) if r else False,
                                   config=_masked(c, r.config) if r else {}, updated_at=r.updated_at if r else None,
                                   tested_at=r.tested_at if r else None, last_test=_json(r.last_test) if r else {}))
    return out


def _json(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else json.loads(v or "{}")


def set_channel(s: TenantSession, channel: str, config: Mapping[str, Any], *, enabled: bool = False) -> ChannelSettings:
    """Owner/admin: save one channel's settings. New or changed settings are saved OFF and untested: nothing leaves
    Racklore until ``send_test`` succeeds and the admin turns the channel on (``set_channel_enabled``). Saving the
    same settings again changes nothing about a tested channel (``enabled`` is then honoured)."""
    _require_admin(s, "change notification channels")
    clean = check_channel_config(channel, config)
    old = one_or_none(s, "select config, tested_at from notification_channel where tenant_id = :t and channel = :c",
                      t=s.tenant_id, c=channel)
    same = old is not None and _json(old.config) == clean and old.tested_at is not None
    r = one_or_none(s, "insert into notification_channel (tenant_id, channel, enabled, config, updated_by, tested_at) "
                       "values (:t, :c, :e, cast(:cfg as jsonb), :by, null) on conflict (tenant_id, channel) do update "
                       "set enabled = excluded.enabled, config = excluded.config, updated_by = excluded.updated_by, "
                       "updated_at = now(), tested_at = case when :same then notification_channel.tested_at end, "
                       "last_test = case when :same then notification_channel.last_test else '{}'::jsonb end "
                       "returning channel, enabled, config, updated_at, tested_at, last_test",
                    t=s.tenant_id, c=channel, e=bool(enabled and same), cfg=json.dumps(clean), by=s.user_id,
                    same=bool(same))
    return ChannelSettings(channel=r.channel, enabled=r.enabled, config=_masked(r.channel, r.config),
                           updated_at=r.updated_at, tested_at=r.tested_at, last_test=_json(r.last_test))


def set_channel_enabled(s: TenantSession, channel: str, enabled: bool) -> ChannelSettings:
    """Owner/admin: turn a saved channel on (only after a successful test) or off."""
    _require_admin(s, "change notification channels")
    r = one_or_none(s, "select channel, enabled, config, updated_at, tested_at, last_test from notification_channel "
                       "where tenant_id = :t and channel = :c", t=s.tenant_id, c=channel)
    if r is None:
        raise StoreNotFound(f"{channel} is not configured", details={"table": "notification_channel"})
    if enabled and r.tested_at is None:
        raise StoreInvalidTransition(f"send a test message to {channel} first: it can be turned on once the test works",
                                     details={"channel": channel, "reason": "not_tested"})
    got = one_or_none(s, "update notification_channel set enabled = :e, updated_by = :by, updated_at = now() "
                         "where tenant_id = :t and channel = :c returning channel, enabled, config, updated_at, "
                         "tested_at, last_test", e=bool(enabled), by=s.user_id, t=s.tenant_id, c=channel)
    return ChannelSettings(channel=got.channel, enabled=got.enabled, config=_masked(got.channel, got.config),
                           updated_at=got.updated_at, tested_at=got.tested_at, last_test=_json(got.last_test))


def request_test(s: TenantSession, channel: str, *, to_user: Optional[UUID] = None) -> Delivery:
    """Owner/admin: queue one test message on a saved channel (sent on the worker's next run, even while the channel
    is still off). Its result decides whether the channel may be turned on."""
    _require_admin(s, "send a test message")
    r = one_or_none(s, "select channel from notification_channel where tenant_id = :t and channel = :c",
                    t=s.tenant_id, c=channel)
    if r is None:
        raise StoreNotFound(f"save the {channel} settings first", details={"table": "notification_channel"})
    uid = to_user or s.user_id
    did = one_or_none(s, "insert into notification_delivery (id, tenant_id, user_id, kind, channel, dedupe_key, subject, "
                         "body, data, status, next_attempt_at) values (:id, :t, :u, 'test', :c, :dk, :sub, :body, "
                         "cast(:data as jsonb), 'pending', null) returning " + _D_COLS,
                      id=uuid7(), t=s.tenant_id, u=uid, c=channel, dk=f"test:{channel}:{uuid7()}",
                      sub="Racklore test message", body="This is a test message from Racklore. If you can read it, "
                      "the channel works.", data=json.dumps({"test": True, "requested_by": str(s.user_id)}))
    return _map_delivery(did)


def record_test(s: ServiceSession, tenant_id: UUID | str, channel: str, ok: bool, error: Optional[str] = None) -> None:
    """Worker: a test message was sent (or failed). Success marks the channel tested; failure clears it and turns the
    channel off, so a broken webhook never keeps sending."""
    info = json.dumps({"ok": bool(ok), "error": (error or "")[:300] or None, "at": datetime.now(UTC).isoformat()})
    execute(s, "update notification_channel set last_test = cast(:i as jsonb), "
               "tested_at = case when :ok then now() end, enabled = case when :ok then enabled else false end "
               "where tenant_id = :t and channel = :c", i=info, ok=bool(ok), t=UUID(str(tenant_id)), c=channel)


def delete_channel(s: TenantSession, channel: str) -> None:
    _require_admin(s, "change notification channels")
    if execute(s, "delete from notification_channel where tenant_id = :t and channel = :c",
               t=s.tenant_id, c=channel) != 1:
        raise StoreNotFound(f"{channel} is not configured", details={"table": "notification_channel"})


def channel_configs(s: ServiceSession, tenant_id: UUID | str) -> dict[str, dict[str, Any]]:
    """Worker (service role): enabled channels with their real settings."""
    return {r.channel: dict(r.config) for r in rows(
        s, "select channel, config from notification_channel where tenant_id = :t and enabled and tested_at is not null",
        t=UUID(str(tenant_id)))}


def saved_channel_config(s: ServiceSession, tenant_id: UUID | str, channel: str) -> Optional[dict[str, Any]]:
    """Worker: a saved channel's real settings for a test message, on or off (None when not saved)."""
    r = one_or_none(s, "select config from notification_channel where tenant_id = :t and channel = :c",
                    t=UUID(str(tenant_id)), c=channel)
    return dict(_json(r.config)) if r else None


# ---- recipients (worker, service role) ----------------------------------------------------------------------

@dataclass(frozen=True)
class Recipient:
    user_id: UUID
    email: Optional[str]
    role: str
    prefs: Prefs
    owned_lines: tuple[UUID, ...] = ()
    member_lines: tuple[UUID, ...] = ()

    @property
    def lines(self) -> tuple[UUID, ...]:
        return tuple(dict.fromkeys(self.owned_lines + self.member_lines))


@dataclass(frozen=True)
class OemRecipient:
    oem_org_id: UUID
    org_name: str
    user_id: UUID
    email: Optional[str]


def recipients(s: ServiceSession, tenant_id: UUID | str) -> list[Recipient]:
    """Every member with sign-in email, effective preferences and lines (service role)."""
    from .personas import default_persona

    t = UUID(str(tenant_id))
    members = rows(s, "select user_id, email, role, persona from notification_recipients(:t)", t=t)
    saved: dict[UUID, list[Any]] = {}
    for r in rows(s, f"select user_id, {_PREF_COLS} from notification_pref where tenant_id = :t", t=t):
        saved.setdefault(r.user_id, []).append(r)
    owned: dict[UUID, list[UUID]] = {}
    member: dict[UUID, list[UUID]] = {}
    for r in rows(s, "select user_id, line_id, role from line_owner where tenant_id = :t order by created_at, line_id",
                  t=t):
        (owned if r.role == "owner" else member).setdefault(r.user_id, []).append(r.line_id)
    return [Recipient(user_id=m.user_id, email=m.email, role=m.role,
                      prefs=effective_prefs(m.user_id, m.persona or default_persona(m.role), saved.get(m.user_id, [])),
                      owned_lines=tuple(owned.get(m.user_id, ())), member_lines=tuple(member.get(m.user_id, ())))
            for m in members]


def oem_recipients(s: ServiceSession) -> list[OemRecipient]:
    return [OemRecipient(oem_org_id=r.oem_org_id, org_name=r.org_name, user_id=r.user_id, email=r.email)
            for r in rows(s, "select oem_org_id, org_name, user_id, email from notification_oem_recipients()")]


# ---- delivery log -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class DeliveryIn:
    kind: str
    channel: str
    dedupe_key: str
    subject: str
    body: str = ""
    data: Mapping[str, Any] = field(default_factory=dict)
    user_id: Optional[UUID] = None
    tenant_id: Optional[UUID] = None
    oem_org_id: Optional[UUID] = None
    status: str = "sent"


@dataclass(frozen=True)
class Delivery:
    id: UUID
    tenant_id: Optional[UUID]
    oem_org_id: Optional[UUID]
    user_id: Optional[UUID]
    kind: str
    channel: str
    dedupe_key: str
    subject: str
    body: str
    data: dict[str, Any]
    status: str
    attempts: int
    error: Optional[str]
    created_at: datetime
    sent_at: Optional[datetime]
    read_at: Optional[datetime]
    next_attempt_at: Optional[datetime] = None


_D_COLS = ("id, tenant_id, oem_org_id, user_id, kind, channel, dedupe_key, subject, body, data, status, attempts, "
           "error, created_at, sent_at, read_at, next_attempt_at")


def _map_delivery(r: Any) -> Delivery:
    data = r.data if isinstance(r.data, dict) else json.loads(r.data or "{}")
    return Delivery(id=r.id, tenant_id=r.tenant_id, oem_org_id=r.oem_org_id, user_id=r.user_id, kind=r.kind,
                    channel=r.channel, dedupe_key=r.dedupe_key, subject=r.subject, body=r.body, data=data,
                    status=r.status, attempts=r.attempts, error=r.error, created_at=r.created_at, sent_at=r.sent_at,
                    read_at=r.read_at, next_attempt_at=r.next_attempt_at)


def check_delivery(d: DeliveryIn) -> DeliveryIn:
    if d.kind not in DELIVERY_KINDS:
        raise _bad("kind", f"kind must be one of {list(DELIVERY_KINDS)}")
    if d.channel not in DELIVERY_CHANNELS:
        raise _bad("channel", f"channel must be one of {list(DELIVERY_CHANNELS)}")
    if d.status not in ("pending", "held", "sent", "failed"):
        raise _bad("status", "a new delivery is pending, held, sent or failed")
    if (d.tenant_id is None) == (d.oem_org_id is None):
        raise _bad("tenant_id", "a delivery belongs to exactly one tenant or one OEM org")
    if not d.dedupe_key or len(d.dedupe_key) > 300:
        raise _bad("dedupe_key", "dedupe_key is 1-300 characters")
    subject = (d.subject or "").strip()[:MAX_SUBJECT] or d.kind
    return replace(d, subject=subject, body=(d.body or "")[:MAX_TEXT])


def claim(s: ServiceSession, d: DeliveryIn) -> Optional[UUID]:
    """Record a delivery once per ``dedupe_key``. Returns its id, or None when it was already recorded (a retried
    job, an overlapping tick): the caller then sends nothing."""
    d = check_delivery(d)
    r = one_or_none(s, "insert into notification_delivery (id, tenant_id, oem_org_id, user_id, kind, channel, "
                       "dedupe_key, subject, body, data, status, sent_at) values (:id, :t, :o, :u, :k, :c, :dk, :sub, "
                       ":body, cast(:data as jsonb), :st, case when :st = 'sent' then now() end) "
                       "on conflict (dedupe_key) do nothing returning id",
                    id=uuid7(), t=d.tenant_id, o=d.oem_org_id, u=d.user_id, k=d.kind, c=d.channel, dk=d.dedupe_key,
                    sub=d.subject, body=d.body, data=json.dumps(dict(d.data), default=str), st=d.status)
    return r.id if r else None


def finish(s: ServiceSession, delivery_id: UUID, status: str, *, attempts: int, error: Optional[str] = None,
           next_attempt_at: Optional[datetime] = None) -> None:
    """Record the outcome of sending (sent / failed / held / bundled). ``next_attempt_at`` is the retry time of a
    pending delivery (backoff); it is cleared for every other outcome."""
    if status not in STATUSES:
        raise _bad("status", f"status must be one of {list(STATUSES)}")
    execute(s, "update notification_delivery set status = :st, attempts = :a, error = :e, "
               "next_attempt_at = case when :st = 'pending' then cast(:nx as timestamptz) end, "
               "sent_at = case when :st = 'sent' then coalesce(sent_at, now()) else sent_at end where id = :id",
            id=delivery_id, st=status, a=max(0, min(int(attempts), 100)), e=(error or None) and error[:500],
            nx=next_attempt_at)


def due_deliveries(s: ServiceSession, tenant_id: UUID | str, now: datetime, *, limit: int = MAX_LIST) -> list[Delivery]:
    """Worker: pending event/digest/test deliveries whose retry time has come, oldest first."""
    return [_map_delivery(r) for r in rows(
        s, f"select {_D_COLS} from notification_delivery where tenant_id = :t and status = 'pending' "
           "and kind in ('event', 'digest', 'test') and (next_attempt_at is null or next_attempt_at <= :now) "
           "order by id limit :n", t=UUID(str(tenant_id)), now=now, n=max(1, min(int(limit), MAX_LIST)))]


def sent_count_since(s: ServiceSession, tenant_id: UUID | str, channel: str, since: datetime) -> int:
    """Worker: messages that went out (or were attempted) on a channel since ``since``: the rate limit counts them."""
    r = one_or_none(s, "select count(*) as n from notification_delivery where tenant_id = :t and channel = :c "
                       "and status in ('sent', 'failed') and kind in ('event', 'digest') and created_at >= :since",
                    t=UUID(str(tenant_id)), c=channel, since=since)
    return int(r.n or 0)


def deliveries_with_status(s: ServiceSession, tenant_id: UUID | str, status: str, *, kind: Optional[str] = None,
                           user_id: Optional[UUID] = None, limit: int = MAX_LIST) -> list[Delivery]:
    """Worker: rows waiting (pending retries, held messages), oldest first."""
    where = ["tenant_id = :t", "status = :st"]
    params: dict[str, Any] = {"t": UUID(str(tenant_id)), "st": status, "n": max(1, min(int(limit), MAX_LIST))}
    if kind:
        where.append("kind = :k")
        params["k"] = kind
    if user_id:
        where.append("user_id = :u")
        params["u"] = user_id
    return [_map_delivery(r) for r in rows(
        s, f"select {_D_COLS} from notification_delivery where {' and '.join(where)} order by id limit :n", **params)]


def alerts_since(s: ServiceSession, tenant_id: UUID | str, user_id: UUID, since: datetime) -> int:
    """How many distinct alerts reached (or were held for) this member since ``since``: the flood rule counts it."""
    r = one_or_none(s, "select count(distinct data->>'group') as n from notification_delivery where tenant_id = :t "
                       "and user_id = :u and kind = 'alert' and created_at >= :since",
                    t=UUID(str(tenant_id)), u=user_id, since=since)
    return int(r.n or 0)


def list_deliveries(s: TenantSession, *, cursor: Optional[str] = None, limit: Optional[int] = None,
                    status: Optional[str] = None, kind: Optional[str] = None, channel: Optional[str] = None,
                    mine: bool = False) -> Page[Delivery]:
    """The delivery log, newest first. Owners/admins see the whole tenant; others only their own (and RLS
    agrees)."""
    if not mine:
        _require_admin(s, "read the delivery log")
    if status is not None and status not in STATUSES:
        raise _bad("status", f"status must be one of {list(STATUSES)}")
    n = clamp_limit(limit)
    where = ["tenant_id = :t"]
    params: dict[str, Any] = {"t": s.tenant_id, "n": n + 1}
    if mine:
        where.append("user_id = :u")
        params["u"] = s.user_id
    for col, v in (("status", status), ("kind", kind), ("channel", channel)):
        if v:
            where.append(f"{col} = :{col}")
            params[col] = v
    key = decode_cursor("notification_delivery", cursor)
    if key:
        where.append("id < :after")
        params["after"] = UUID(key[0])
    got = rows(s, f"select {_D_COLS} from notification_delivery where {' and '.join(where)} order by id desc limit :n",
               **params)
    items = [_map_delivery(r) for r in got[:n]]
    nxt = encode_cursor("notification_delivery", [got[n - 1].id]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


def inbox(s: TenantSession, *, unread_only: bool = False, limit: int = 50) -> list[Delivery]:
    """The caller's in-app notifications, newest first."""
    extra = " and read_at is null" if unread_only else ""
    return [_map_delivery(r) for r in rows(
        s, f"select {_D_COLS} from notification_delivery where tenant_id = :t and user_id = :u and channel = 'in_app' "
           f"and status = 'sent'{extra} order by id desc limit :n",
        t=s.tenant_id, u=s.user_id, n=max(1, min(int(limit), 200)))]


def mark_read(s: TenantSession, delivery_id: UUID) -> None:
    n = execute(s, "update notification_delivery set read_at = coalesce(read_at, now()) where id = :id "
                   "and user_id = :u and tenant_id = :t", id=delivery_id, u=s.user_id, t=s.tenant_id)
    if n != 1:
        raise StoreNotFound("notification not found", details={"table": "notification_delivery",
                                                               "id": str(delivery_id)})


def request_retry(s: TenantSession, delivery_id: UUID) -> Delivery:
    """Owner/admin: queue a failed delivery to be sent again on the next run."""
    _require_admin(s, "retry a delivery")
    r = one_or_none(s, f"select {_D_COLS} from notification_delivery where id = :id and tenant_id = :t",
                    id=delivery_id, t=s.tenant_id)
    if r is None:
        raise StoreNotFound("delivery not found", details={"table": "notification_delivery", "id": str(delivery_id)})
    if r.status != "failed":
        raise StoreInvalidTransition(f"only a failed delivery can be retried (this one is {r.status})",
                                     details={"status": r.status})
    got = one_or_none(s, "update notification_delivery set status = 'pending', attempts = 0, next_attempt_at = null "
                         f"where id = :id returning {_D_COLS}", id=delivery_id)
    return _map_delivery(got)


# ---- window readers (counts for the schedules) --------------------------------------------------------------

@dataclass(frozen=True)
class LineInfo:
    id: UUID
    name: str
    plant_id: UUID
    plant_name: str


@dataclass(frozen=True)
class LineCalendar:
    line_id: UUID
    line_name: str
    tz: str
    shifts: list[dict[str, Any]]
    planned_output: Optional[int]


@dataclass(frozen=True)
class IncidentCounts:
    opened: int
    resolved: int
    open_now: int
    critical_opened: int


@dataclass(frozen=True)
class WorkToday:
    open_incidents: int
    actions_due_today: int
    actions_overdue: int
    pm_due: int


@dataclass(frozen=True)
class CriticalFault:
    id: UUID
    title: str
    line_id: Optional[UUID]
    line_name: Optional[str]
    machine_name: Optional[str]
    fault_code: Optional[str]
    started_at: datetime


@dataclass(frozen=True)
class SpareLow:
    id: UUID
    part: str
    quantity: int
    min_qty: int


@dataclass(frozen=True)
class Bulletin:
    id: UUID
    title: str
    severity: str
    version: int
    oem_name: str
    model: str
    published_at: datetime
    line_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class OemStat:
    kind: str
    key: str
    model: str
    plant_count: int
    event_count: int
    value: Optional[float]


def _ids(v: Sequence[UUID]) -> list[UUID]:
    return [UUID(str(x)) for x in v][:MAX_LIST]


def lines(s: TenantSession) -> list[LineInfo]:
    return [LineInfo(id=r.id, name=r.name, plant_id=r.plant_id, plant_name=r.plant_name) for r in rows(
        s, "select l.id, l.name, l.plant_id, p.name as plant_name from line l join plant p on p.id = l.plant_id "
           "order by p.name, l.name limit :n", n=MAX_LIST)]


def calendars(s: TenantSession) -> list[LineCalendar]:
    """Every line with a shift calendar (brief 93)."""
    out = []
    for r in rows(s, "select c.line_id, l.name, c.tz, c.shifts, c.planned_output from line_shift_calendar c "
                     "join line l on l.id = c.line_id order by l.name limit :n", n=MAX_LIST):
        shifts = r.shifts if isinstance(r.shifts, list) else json.loads(r.shifts or "[]")
        out.append(LineCalendar(line_id=r.line_id, line_name=r.name, tz=r.tz, shifts=shifts,
                                planned_output=r.planned_output))
    return out


_ON_LINES = "coalesce(i.line_id, m.line_id) = any(:lines)"


def incident_counts(s: TenantSession, line_ids: Sequence[UUID], start: datetime, end: datetime) -> IncidentCounts:
    """Incidents on these lines: opened and resolved in [start, end), open at ``end``, critical (severity 1)
    opened."""
    r = one_or_none(s, "select "
                       "count(*) filter (where i.started_at >= :a and i.started_at < :b) as opened, "
                       "count(*) filter (where i.resolved_at >= :a and i.resolved_at < :b) as resolved, "
                       "count(*) filter (where i.started_at < :b and (i.resolved_at is null or i.resolved_at >= :b) "
                       "  and i.status not in ('closed')) as open_now, "
                       "count(*) filter (where i.severity = 1 and i.started_at >= :a and i.started_at < :b) as crit "
                       f"from incident i left join machine m on m.id = i.machine_id where {_ON_LINES}",
                    a=start, b=end, lines=_ids(line_ids))
    return IncidentCounts(opened=int(r.opened or 0), resolved=int(r.resolved or 0), open_now=int(r.open_now or 0),
                          critical_opened=int(r.crit or 0))


def voice_entries(s: TenantSession, line_ids: Sequence[UUID], start: datetime, end: datetime) -> int:
    """Timeline entries made with the voice button (``data.via = "voice"``) on these lines in [start, end)."""
    r = one_or_none(s, "select count(*) as n from incident_event e join incident i on i.tenant_id = e.tenant_id "
                       "and i.id = e.incident_id left join machine m on m.id = i.machine_id "
                       f"where e.data->>'via' = 'voice' and e.ts >= :a and e.ts < :b and {_ON_LINES}",
                    a=start, b=end, lines=_ids(line_ids))
    return int(r.n or 0)


def work_today(s: TenantSession, line_ids: Sequence[UUID], day: date) -> WorkToday:
    """Maintenance's day: open incidents on their lines, incident actions due today / overdue, PM tasks due."""
    lid = _ids(line_ids)
    inc = one_or_none(s, f"select count(*) as n from incident i left join machine m on m.id = i.machine_id "
                         f"where i.status in ('open', 'monitoring') and {_ON_LINES}", lines=lid)
    act = one_or_none(s, "select count(*) filter (where a.due_on = :d) as today, "
                         "count(*) filter (where a.due_on < :d) as overdue from incident_action a "
                         "join incident i on i.tenant_id = a.tenant_id and i.id = a.incident_id "
                         f"left join machine m on m.id = i.machine_id where a.status = 'open' and {_ON_LINES}",
                      d=day, lines=lid)
    end = datetime.combine(day + timedelta(days=1), time(0), UTC)
    pm = one_or_none(s, "select count(*) as n from pm_task p join machine m on m.id = p.machine_id "
                        "where p.status = 'active' and p.interval_days is not null "
                        "and coalesce(p.line_id, m.line_id) = any(:lines) "
                        "and (p.last_done_at is null or p.last_done_at + make_interval(days => p.interval_days) < :e)",
                     lines=lid, e=end)
    return WorkToday(open_incidents=int(inc.n or 0), actions_due_today=int(act.today or 0),
                     actions_overdue=int(act.overdue or 0), pm_due=int(pm.n or 0))


def critical_faults(s: TenantSession, since: datetime, until: datetime) -> list[CriticalFault]:
    """Severity-1 incidents that started in [since, until) and are not resolved."""
    return [CriticalFault(id=r.id, title=r.title, line_id=r.line_id, line_name=r.line_name, machine_name=r.machine_name,
                          fault_code=r.fault_code, started_at=r.started_at) for r in rows(
        s, "select i.id, i.title, coalesce(i.line_id, m.line_id) as line_id, l.name as line_name, "
           "m.name as machine_name, i.fault_code, i.started_at from incident i "
           "left join machine m on m.id = i.machine_id left join line l on l.id = coalesce(i.line_id, m.line_id) "
           "where i.severity = 1 and i.status in ('open', 'monitoring') and i.started_at >= :a and i.started_at < :b "
           "order by i.started_at, i.id limit :n", a=since, b=until, n=MAX_LIST)]


def spares_below_min(s: TenantSession) -> list[SpareLow]:
    """Storeroom items with a minimum set and fewer on the shelf."""
    return [SpareLow(id=r.id, part=r.part, quantity=r.quantity, min_qty=r.min_qty) for r in rows(
        s, "select id, coalesce(nullif(raw_part_number, ''), nullif(raw_description, ''), id::text) as part, "
           "quantity, min_qty from storeroom_item where min_qty is not null and quantity < min_qty "
           "order by id limit :n", n=MAX_LIST)]


def bulletins(s: TenantSession, since: datetime) -> list[Bulletin]:
    """Published OEM service bulletins since ``since`` for machine models this tenant runs (brief 100)."""
    got = rows(s, "select p.id, p.title, p.severity, p.current_version, o.name as oem_name, pr.model, p.published_at, "
                  "array_agg(distinct m.line_id) filter (where m.line_id is not null) as line_ids "
                  "from oem_publication p join oem_product pr on pr.id = p.product_id "
                  "join oem_org o on o.id = p.oem_org_id and o.status = 'active' "
                  "join machine m on lower(btrim(m.oem)) = lower(o.name) and lower(btrim(m.model)) = lower(pr.model) "
                  "where p.kind = 'service_bulletin' and p.status = 'published' and p.published_at >= :since "
                  "group by p.id, o.name, pr.model order by p.published_at, p.id limit :n", since=since, n=MAX_LIST)
    return [Bulletin(id=r.id, title=r.title, severity=r.severity, version=r.current_version, oem_name=r.oem_name,
                     model=r.model, published_at=r.published_at, line_ids=tuple(r.line_ids or ())) for r in got]


def oem_stats(s: ServiceSession, oem_org_id: UUID) -> list[OemStat]:
    """Service role: the org's anonymised field stats (k >= 3 already enforced by the table)."""
    return [OemStat(kind=r.kind, key=r.key, model=r.model, plant_count=r.plant_count, event_count=r.event_count,
                    value=float(r.value) if r.value is not None else None) for r in rows(
        s, "select f.kind, f.key, pr.model, f.plant_count, f.event_count, f.value from oem_field_stat f "
           "join oem_product pr on pr.id = f.product_id where f.oem_org_id = :o "
           "order by f.event_count desc, f.key limit 50", o=oem_org_id)]


__all__ = ["ALERT_TYPES", "Bulletin", "CHANNELS", "ChannelSettings", "CriticalFault", "DEFAULTS", "DELIVERY_KINDS",
           "Delivery", "DeliveryIn", "IncidentCounts", "KINDS", "LineCalendar", "LineInfo", "OEM_MONTHLY_SCHEDULE",
           "OemRecipient", "OemStat", "PERSONAS", "Pref", "PrefIn", "Prefs", "Recipient", "SETTINGS_CHANNELS",
           "STATUSES", "Schedule", "DELIVERY_CHANNELS", "SMS_PROVIDERS", "due_deliveries", "record_test", "request_test", "saved_channel_config", "sent_count_since", "set_channel_enabled", "SpareLow", "WEBHOOK_HOSTS", "WorkToday", "alerts_since", "bulletins",
           "calendars", "channel_configs", "check_channel_config", "check_channels", "check_delivery", "check_pref",
           "check_tz", "claim", "critical_faults", "default_prefs", "deliveries_with_status", "delete_channel",
           "effective_prefs", "finish", "get_channels", "get_prefs", "inbox", "incident_counts", "lines",
           "list_deliveries", "mark_read", "mask_url", "oem_recipients", "oem_stats", "parse_schedule",
           "recipients", "request_retry", "reset_prefs", "set_channel", "set_prefs", "spares_below_min",
           "voice_entries", "work_today"]
