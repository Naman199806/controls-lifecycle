"""Notifications that reach people (brief 204): the fixed rules, no database and no network.

* ``decide``: one event, one person, one channel -> send now, hold (quiet hours), fold into a digest, or skip.
* ``render``: the words. Short, plant words, a link back. SMS carries a title and a link only. A restricted ticket
  says "You have a restricted ticket" and nothing else.
* ``build_person_digest`` / ``build_team_digest``: counts from the facts handed in (the worker reads them from the
  tickets table); nothing is worded by a model.
* Signed unsubscribe tokens (HMAC-SHA256), so the link in an email works without a login.
* ``backoff`` / ``RATE_LIMITS``: the retry schedule and the per-channel ceiling.

Outbound only. Nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

MODES = ("everything", "assigned", "digest", "off")
MODE_LABELS = {"everything": "Everything", "assigned": "Only what is assigned to me, and escalations",
               "digest": "Digest only", "off": "Off"}
MODE_CHANNELS = ("in_app", "email", "teams", "slack", "sms")
PERSONAL_CHANNELS = ("in_app", "email", "sms")          # sent to one person; Teams and Slack post to a team
TEAM_CHANNELS = ("teams", "slack")
OUTSIDE = ("email", "sms", "teams", "slack")             # leaves Racklore
DEFAULT_MODES = {"in_app": "everything", "email": "assigned", "sms": "off", "teams": "off", "slack": "off"}

EVENT_TYPES = ("ticket_assigned", "ticket_escalated", "ticket_comment", "ticket_status", "signoff_requested",
               "line_book_changed", "safety_alert", "data_quality")
TEAM_EVENTS = ("ticket_assigned", "ticket_escalated", "safety_alert", "data_quality")

RESTRICTED_TEXT = "You have a restricted ticket"
SMS_MAX = 160
MAX_ATTEMPTS = 5
BACKOFF = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2))
#: (messages, window) per tenant and channel. Past it a message waits for the next tick; it is never dropped.
RATE_LIMITS: dict[str, tuple[int, timedelta]] = {
    "email": (60, timedelta(minutes=1)), "sms": (10, timedelta(minutes=1)),
    "teams": (20, timedelta(minutes=1)), "slack": (20, timedelta(minutes=1)),
}


@dataclass(frozen=True)
class Event:
    event_type: str
    title: str
    link: str = "/"
    restricted: bool = False
    urgent: bool = False
    assigned_to: tuple[UUID, ...] = ()
    escalation: bool = False
    audience: tuple[UUID, ...] = ()
    team_id: Optional[UUID] = None
    id: Optional[UUID] = None

    def people(self) -> tuple[UUID, ...]:
        return tuple(dict.fromkeys(self.assigned_to + self.audience))


@dataclass(frozen=True)
class Decision:
    action: str                         # send | hold | digest | skip
    reason: str = ""


def mode_for(modes: Mapping[str, str], channel: str) -> str:
    return modes.get(channel) or DEFAULT_MODES[channel]


def decide(event: Event, user_id: UUID, channel: str, mode: str, *, quiet: bool = False,
           safety_ignores_quiet: bool = False) -> Decision:
    """What to do with ``event`` for one person on one personal channel."""
    if user_id not in event.people():
        return Decision("skip", "not concerned")
    if channel == "in_app":
        return Decision("send")                                   # the inbox is always on
    if mode == "off":
        return Decision("skip", "channel off")
    if mode == "digest":
        return Decision("digest", "digest only")
    if mode == "assigned" and not (user_id in event.assigned_to or event.escalation):
        return Decision("digest", "not assigned to me")           # still in the next digest, not a ping
    if quiet and not (event.urgent and safety_ignores_quiet):
        return Decision("hold", "quiet hours")
    return Decision("send")


def _reason(event: Event, user_id: Optional[UUID]) -> str:
    if event.event_type == "ticket_escalated" or event.escalation:
        return "Escalated"
    if event.event_type == "ticket_assigned":
        return "Assigned to you" if user_id in event.assigned_to else "Assigned"
    return {"ticket_comment": "New comment", "ticket_status": "Status changed", "signoff_requested": "Sign-off needed",
            "line_book_changed": "Line book changed: please read and acknowledge",
            "safety_alert": "Safety", "data_quality": "Data quality"}.get(event.event_type, "Update")


def _url(app_url: str, link: str) -> str:
    return app_url.rstrip("/") + (link if link.startswith("/") else "/" + link)


def render(event: Event, channel: str, user_id: Optional[UUID], app_url: str,
           unsubscribe_url: Optional[str] = None) -> tuple[str, str]:
    """(subject, body). The same words everywhere, shorter on SMS, nothing sensitive for a restricted ticket."""
    url = _url(app_url, event.link)
    if event.restricted:
        subject = RESTRICTED_TEXT
        body = f"{RESTRICTED_TEXT}. {url}"
        if channel == "sms":
            return subject, body[:SMS_MAX]
    else:
        why = _reason(event, user_id)
        subject = f"{why}: {event.title}"[:300]
        if channel == "sms":
            room = SMS_MAX - len(url) - 1
            return subject, f"{event.title[:max(10, room)]} {url}"[:SMS_MAX] if room > 10 else url[:SMS_MAX]
        body = f"{subject}\n{url}"
    if channel == "email" and unsubscribe_url:
        body += f"\n\nStop these emails: {unsubscribe_url}"
    return subject, body


# ---- digests ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class DigestTicket:
    number: int
    title: str
    status: str
    due_on: Optional[date] = None
    restricted: bool = False
    team_id: Optional[UUID] = None
    assignees: tuple[UUID, ...] = ()
    priority: str = "normal"

    def label(self) -> str:
        return f"#{self.number} {'(restricted)' if self.restricted else self.title}"


OPEN = ("new", "todo", "in_progress", "waiting")


def is_open(t: DigestTicket) -> bool:
    return t.status in OPEN


def is_overdue(t: DigestTicket, today: date) -> bool:
    return is_open(t) and t.due_on is not None and t.due_on < today


def is_waiting_for(t: DigestTicket, user_id: UUID) -> bool:
    return user_id in t.assignees and t.status in ("new", "todo")


@dataclass(frozen=True)
class Digest:
    subject: str
    body: str
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not self.data.get("counts") or not any(self.data["counts"].values())


def _lines(items: Sequence[DigestTicket], limit: int = 5) -> list[str]:
    out = [f"  - {t.label()}" for t in items[:limit]]
    if len(items) > limit:
        out.append(f"  - and {len(items) - limit} more")
    return out


def build_person_digest(user_id: UUID, tickets: Sequence[DigestTicket], today: date, *,
                        signoffs_waiting: int = 0, line_book: Sequence[str] = (), app_url: str = "") -> Digest:
    """Daily, per person: open, overdue, waiting for you, line book changes you must acknowledge."""
    mine = [t for t in tickets if user_id in t.assignees and is_open(t)]
    overdue = [t for t in mine if is_overdue(t, today)]
    waiting = [t for t in mine if is_waiting_for(t, user_id)]
    counts = {"open": len(mine), "overdue": len(overdue), "waiting_for_you": len(waiting) + signoffs_waiting,
              "line_book_to_acknowledge": len(line_book)}
    parts = [f"Your day, {today.isoformat()}",
             f"Open {counts['open']}, overdue {counts['overdue']}, waiting for you {counts['waiting_for_you']}"]
    if overdue:
        parts += ["Overdue:"] + _lines(overdue)
    if waiting:
        parts += ["Waiting for you:"] + _lines(waiting)
    if signoffs_waiting:
        parts.append(f"Sign-offs waiting for your team: {signoffs_waiting}")
    if line_book:
        parts += ["Line book changes to acknowledge:"] + [f"  - {x}" for x in line_book[:5]]
    if app_url:
        parts.append(app_url.rstrip("/") + "/tickets")
    return Digest(subject=f"Your day: {counts['open']} open, {counts['overdue']} overdue",
                  body="\n".join(parts), data={"counts": counts, "day": today.isoformat(), "scope": "person"})


def build_team_digest(team_name: str, shift_label: str, tickets: Sequence[DigestTicket], today: date,
                      app_url: str = "") -> Digest:
    """Per team per shift: what the team is carrying into the shift."""
    open_ = [t for t in tickets if is_open(t)]
    overdue = [t for t in open_ if is_overdue(t, today)]
    unstarted = [t for t in open_ if t.status in ("new", "todo")]
    counts = {"open": len(open_), "overdue": len(overdue), "not_started": len(unstarted)}
    parts = [f"{team_name}, {shift_label}", f"Open {counts['open']}, overdue {counts['overdue']}, "
             f"not started {counts['not_started']}"]
    if overdue:
        parts += ["Overdue:"] + _lines(overdue)
    if app_url:
        parts.append(app_url.rstrip("/") + "/tickets")
    return Digest(subject=f"{team_name}, {shift_label}: {counts['open']} open, {counts['overdue']} overdue",
                  body="\n".join(parts), data={"counts": counts, "team": team_name, "scope": "team"})


# ---- retry and rate ------------------------------------------------------------------------------------------

def backoff(attempts: int) -> timedelta:
    """Wait before attempt number ``attempts + 1`` (attempts already made, at least 1)."""
    return BACKOFF[max(0, min(attempts - 1, len(BACKOFF) - 1))]


# ---- unsubscribe tokens --------------------------------------------------------------------------------------

def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


_MAC_BYTES = 16


def sign_unsubscribe(secret: str, tenant_id: UUID, user_id: UUID, channel: str = "email") -> str:
    """A short token (about 66 characters) that proves the link came from us: version, tenant, person, channel and a
    16-byte HMAC-SHA256. No expiry: an old email must still unsubscribe."""
    if not secret:
        raise ValueError("a signing secret is required")
    if channel not in MODE_CHANNELS:
        raise ValueError("unknown channel")
    msg = b"\x01" + tenant_id.bytes + user_id.bytes + bytes([MODE_CHANNELS.index(channel)])
    return _b64(msg + hmac.new(secret.encode(), msg, hashlib.sha256).digest()[:_MAC_BYTES])


def verify_unsubscribe(secret: str, token: str) -> Optional[tuple[UUID, UUID, str]]:
    """(tenant_id, user_id, channel), or None for a token that is forged, cut off or not ours."""
    try:
        raw = _unb64(token)
        msg, mac = raw[:-_MAC_BYTES], raw[-_MAC_BYTES:]
        if not secret or len(msg) != 34 or msg[0] != 1:
            return None
        if not hmac.compare_digest(hmac.new(secret.encode(), msg, hashlib.sha256).digest()[:_MAC_BYTES], mac):
            return None
        return UUID(bytes=msg[1:17]), UUID(bytes=msg[17:33]), MODE_CHANNELS[msg[33]]
    except (ValueError, TypeError, IndexError):
        return None


__all__ = ["BACKOFF", "DEFAULT_MODES", "Decision", "Digest", "DigestTicket", "EVENT_TYPES", "Event", "MAX_ATTEMPTS",
           "MODES", "MODE_CHANNELS", "MODE_LABELS", "OUTSIDE", "PERSONAL_CHANNELS", "RATE_LIMITS", "RESTRICTED_TEXT",
           "SMS_MAX", "TEAM_CHANNELS", "TEAM_EVENTS", "backoff", "build_person_digest", "build_team_digest", "decide",
           "is_open", "is_overdue", "is_waiting_for", "mode_for", "render", "sign_unsubscribe", "verify_unsubscribe"]
