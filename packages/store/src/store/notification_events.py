"""Notifications that reach people (brief 204): events in, modes and settings, digest facts, unsubscribe.

* ``emit``: tickets, routing/escalation and the line book call this (inside their own transaction, as the signed-in
  member) when something happens that people should hear about. One row per thing; ``dedupe_key`` makes a retried
  request harmless. The worker turns each event into deliveries.
* ``get_modes`` / ``set_modes``: a person's mode per channel (everything | assigned | digest | off) and their own SMS
  number. ``get_settings`` / ``set_settings``: the plant setting for urgent safety items and quiet hours.
* Worker (service role) readers: open events, modes, digest facts. Counts and lists only; nothing is worded by a model.

Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput
from .notification_rules import DEFAULT_MODES, EVENT_TYPES, MODE_CHANNELS, MODES, DigestTicket, Event
from .session import ServiceSession, TenantSession
from .tenants import MANAGER_ROLES, TenantForbidden
from .walkdowns import uuid7

MAX_OPEN_EVENTS = 200
MAX_TICKETS = 5000
LINK_OK = re.compile(r"^/[A-Za-z0-9/_\-?=&.#%]{0,298}$")


def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


# ---- events -------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class EventIn:
    event_type: str
    title: str
    dedupe_key: str
    link: str = "/"
    ref_kind: str = "ticket"
    ref_id: Optional[UUID] = None
    restricted: bool = False
    urgent: bool = False
    escalation: bool = False
    assigned_to: Sequence[UUID] = ()
    audience: Sequence[UUID] = ()
    team_id: Optional[UUID] = None
    actor_id: Optional[UUID] = None


def check_event(e: EventIn) -> EventIn:
    if e.event_type not in EVENT_TYPES:
        raise _bad("event_type", f"event_type must be one of {list(EVENT_TYPES)}")
    title = " ".join((e.title or "").split())[:200]
    if not title:
        raise _bad("title", "title is required")
    if not LINK_OK.match(e.link or ""):
        raise _bad("link", "link must be a path inside the app, like /tickets/1042")
    if not e.dedupe_key or len(e.dedupe_key) > 200:
        raise _bad("dedupe_key", "dedupe_key is 1-200 characters")
    if len(e.assigned_to) > 50 or len(e.audience) > 500:
        raise _bad("audience", "too many people on one event")
    return EventIn(**{**e.__dict__, "title": title})


def emit(s: TenantSession, e: EventIn) -> Optional[UUID]:
    """Record one event for the worker. None when the same ``dedupe_key`` was already recorded."""
    e = check_event(e)
    event_id = uuid7()
    r = one_or_none(s, "select emit_notification_event(:id, :t, :et, :rk, :rid, :title, :link, :res, :urg, :asg, :esc, "
                       ":aud, :team, :actor, :dk) as made",
                    id=event_id, t=s.tenant_id, et=e.event_type, rk=e.ref_kind, rid=e.ref_id, title=e.title,
                    link=e.link, res=e.restricted, urg=e.urgent, asg=list(dict.fromkeys(e.assigned_to)),
                    esc=e.escalation, aud=list(dict.fromkeys(e.audience)), team=e.team_id,
                    actor=e.actor_id or s.user_id, dk=e.dedupe_key)
    return event_id if r.made else None


def open_events(s: ServiceSession, tenant_id: UUID | str, limit: int = MAX_OPEN_EVENTS) -> list[Event]:
    """Worker: events not yet turned into deliveries, oldest first."""
    return [Event(id=r.id, event_type=r.event_type, title=r.title, link=r.link, restricted=r.restricted,
                  urgent=r.urgent, assigned_to=tuple(r.assigned_to or ()), escalation=r.escalation,
                  audience=tuple(r.audience or ()), team_id=r.team_id)
            for r in rows(s, "select id, event_type, title, link, restricted, urgent, assigned_to, escalation, audience, "
                             "team_id from notification_event where tenant_id = :t and processed_at is null "
                             "order by id limit :n", t=UUID(str(tenant_id)), n=max(1, min(int(limit), MAX_OPEN_EVENTS)))]


def mark_processed(s: ServiceSession, event_id: UUID) -> None:
    execute(s, "update notification_event set processed_at = now() where id = :id", id=event_id)


# ---- settings and modes -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Settings:
    safety_ignores_quiet: bool = False
    updated_at: Optional[datetime] = None


def get_settings(s: TenantSession) -> Settings:
    r = one_or_none(s, "select safety_ignores_quiet, updated_at from notification_setting where tenant_id = :t",
                    t=s.tenant_id)
    return Settings(bool(r.safety_ignores_quiet), r.updated_at) if r else Settings()


def set_settings(s: TenantSession, *, safety_ignores_quiet: bool) -> Settings:
    role = one_or_none(s, "select role from tenant_member where tenant_id = :t and user_id = :u",
                       t=s.tenant_id, u=s.user_id)
    if role is None or role.role not in MANAGER_ROLES:
        raise TenantForbidden("only an owner or admin can change notification settings",
                              details={"action": "change notification settings"})
    r = one_or_none(s, "insert into notification_setting (tenant_id, safety_ignores_quiet, updated_by) values "
                       "(:t, :v, :u) on conflict (tenant_id) do update set safety_ignores_quiet = excluded.safety_ignores_quiet, "
                       "updated_by = excluded.updated_by, updated_at = now() returning safety_ignores_quiet, updated_at",
                    t=s.tenant_id, v=bool(safety_ignores_quiet), u=s.user_id)
    return Settings(bool(r.safety_ignores_quiet), r.updated_at)


def service_settings(s: ServiceSession, tenant_id: UUID | str) -> Settings:
    r = one_or_none(s, "select safety_ignores_quiet, updated_at from notification_setting where tenant_id = :t",
                    t=UUID(str(tenant_id)))
    return Settings(bool(r.safety_ignores_quiet), r.updated_at) if r else Settings()


@dataclass(frozen=True)
class Modes:
    modes: Mapping[str, str] = field(default_factory=lambda: dict(DEFAULT_MODES))
    phone: Optional[str] = None


def check_modes(modes: Mapping[str, str], phone: Optional[str]) -> None:
    for ch, m in modes.items():
        if ch not in MODE_CHANNELS:
            raise _bad("channel", f"channel must be one of {list(MODE_CHANNELS)}")
        if m not in MODES:
            raise _bad(f"modes.{ch}", f"mode must be one of {list(MODES)}")
    if modes.get("in_app") == "off":
        raise _bad("modes.in_app", "the in-app inbox is always on")
    if phone and not re.match(r"^\+[0-9]{7,15}$", phone):
        raise _bad("phone", "phone must look like +15551234567")
    if modes.get("sms") not in (None, "off") and not phone:
        raise _bad("phone", "add your mobile number to get text messages")


def _effective(saved: Mapping[str, str]) -> dict[str, str]:
    return {**DEFAULT_MODES, **saved}


def get_modes(s: TenantSession) -> Modes:
    got = rows(s, "select channel, mode, phone from notification_mode where tenant_id = :t and user_id = :u",
               t=s.tenant_id, u=s.user_id)
    phone = next((r.phone for r in got if r.phone), None)
    return Modes(_effective({r.channel: r.mode for r in got}), phone)


def set_modes(s: TenantSession, modes: Mapping[str, str], phone: Optional[str] = None) -> Modes:
    """Save the caller's modes (channels not named keep their current value) and mobile number."""
    current = get_modes(s)
    phone = current.phone if phone is None else ((phone or "").strip() or None)       # None keeps the saved number
    merged = {**current.modes, **modes}
    check_modes(merged, phone)
    for ch, m in merged.items():
        execute(s, "insert into notification_mode (tenant_id, user_id, channel, mode, phone) values "
                   "(:t, :u, :c, :m, :p) on conflict (tenant_id, user_id, channel) do update set "
                   "mode = excluded.mode, phone = excluded.phone, updated_at = now()",
                t=s.tenant_id, u=s.user_id, c=ch, m=m, p=phone if ch == "sms" else None)
    return get_modes(s)


def service_modes(s: ServiceSession, tenant_id: UUID | str) -> dict[UUID, Modes]:
    """Worker: every member's saved modes and number (members with nothing saved are absent: defaults apply)."""
    out: dict[UUID, dict[str, str]] = {}
    phones: dict[UUID, str] = {}
    for r in rows(s, "select user_id, channel, mode, phone from notification_mode where tenant_id = :t",
                  t=UUID(str(tenant_id))):
        out.setdefault(r.user_id, {})[r.channel] = r.mode
        if r.phone:
            phones[r.user_id] = r.phone
    return {u: Modes(_effective(m), phones.get(u)) for u, m in out.items()}


def unsubscribe(s: ServiceSession, tenant_id: UUID, user_id: UUID, channel: str) -> bool:
    """Public unsubscribe link (signed token, no login): turn one channel off for one member. False when that
    person is not a member of that tenant."""
    if channel not in MODE_CHANNELS or channel == "in_app":
        raise _bad("channel", "only email, SMS, Teams or Slack can be turned off")
    n = execute(s, "insert into notification_mode (tenant_id, user_id, channel, mode) select tenant_id, user_id, :c, 'off' "
                   "from tenant_member where tenant_id = :t and user_id = :u "
                   "on conflict (tenant_id, user_id, channel) do update set mode = 'off', updated_at = now()",
                t=tenant_id, u=user_id, c=channel)
    return n == 1


# ---- digest facts (worker, service role) --------------------------------------------------------------------

@dataclass(frozen=True)
class TeamInfo:
    id: UUID
    plant_id: UUID
    name: str
    members: tuple[UUID, ...]
    shifts: tuple[Mapping[str, Any], ...]
    tz: str = "UTC"


def _jlist(v: Any) -> list[Any]:
    return v if isinstance(v, list) else json.loads(v or "[]")


def open_tickets(s: ServiceSession, tenant_id: UUID | str) -> list[DigestTicket]:
    """Every open ticket of the tenant with its assignees (the owner counts as an assignee)."""
    t = UUID(str(tenant_id))
    assignees: dict[UUID, list[UUID]] = {}
    for r in rows(s, "select a.ticket_id, a.user_id from ticket_assignee a join ticket k on k.id = a.ticket_id "
                     "where a.tenant_id = :t and k.status in ('new', 'todo', 'in_progress', 'waiting') limit :n",
                  t=t, n=MAX_TICKETS * 5):
        assignees.setdefault(r.ticket_id, []).append(r.user_id)
    out = []
    for r in rows(s, "select id, number, title, status, due_on, restricted, team_id, owner_id, priority from ticket "
                     "where tenant_id = :t and status in ('new', 'todo', 'in_progress', 'waiting') order by number "
                     "limit :n", t=t, n=MAX_TICKETS):
        who = tuple(dict.fromkeys([*assignees.get(r.id, []), r.owner_id]))
        out.append(DigestTicket(number=r.number, title=r.title, status=r.status, due_on=r.due_on,
                                restricted=r.restricted, team_id=r.team_id, assignees=who, priority=r.priority))
    return out


def teams_with_shifts(s: ServiceSession, tenant_id: UUID | str) -> list[TeamInfo]:
    t = UUID(str(tenant_id))
    members: dict[UUID, list[UUID]] = {}
    for r in rows(s, "select team_id, user_id from team_member where tenant_id = :t order by user_id limit 20000", t=t):
        members.setdefault(r.team_id, []).append(r.user_id)
    shifts = {r.plant_id: _jlist(r.shifts) for r in rows(
        s, "select plant_id, shifts from routing_setting where tenant_id = :t", t=t)}
    tz = one_or_none(s, "select tz from line_shift_calendar where tenant_id = :t order by line_id limit 1", t=t)
    return [TeamInfo(id=r.id, plant_id=r.plant_id, name=r.name, members=tuple(members.get(r.id, ())),
                     shifts=tuple(shifts.get(r.plant_id) or _jlist(DEFAULT_SHIFTS)), tz=tz.tz if tz else "UTC")
            for r in rows(s, "select id, plant_id, name from team where tenant_id = :t order by plant_id, position "
                             "limit 500", t=t)]


DEFAULT_SHIFTS = ('[{"id": "day", "label": "day shift", "start": "06:00", "end": "14:00"}, '
                  '{"id": "evening", "label": "evening shift", "start": "14:00", "end": "22:00"}, '
                  '{"id": "night", "label": "night shift", "start": "22:00", "end": "06:00"}]')


def open_signoffs_by_team(s: ServiceSession, tenant_id: UUID | str) -> dict[UUID, int]:
    return {r.team_id: int(r.n) for r in rows(
        s, "select team_id, count(*) as n from ticket_signoff where tenant_id = :t and done_at is null "
           "group by team_id", t=UUID(str(tenant_id)))}


def member_teams(s: ServiceSession, tenant_id: UUID | str) -> dict[UUID, tuple[UUID, ...]]:
    out: dict[UUID, list[UUID]] = {}
    for r in rows(s, "select user_id, team_id from team_member where tenant_id = :t limit 20000", t=UUID(str(tenant_id))):
        out.setdefault(r.user_id, []).append(r.team_id)
    return {u: tuple(v) for u, v in out.items()}


__all__ = ["DEFAULT_SHIFTS", "EventIn", "Modes", "Settings", "TeamInfo", "check_event", "check_modes", "emit",
           "get_modes", "get_settings", "mark_processed", "member_teams", "open_events", "open_signoffs_by_team",
           "open_tickets", "service_modes", "service_settings", "set_modes", "set_settings", "teams_with_shifts",
           "unsubscribe"]
