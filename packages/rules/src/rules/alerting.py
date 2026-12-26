"""Line-owner alerts (brief 129): who gets told when, deterministic. No LLM, no network, no clock of its own.

``plan`` takes facts the worker read (a stop, a shift's OEE, a PLC change nobody approved, a review that waits, a
critical spare below its minimum), each person's rules, the alerts already sent, and "now". It returns what to send
and what was held back, each with the rule id that decided it.

* ``ALERT-THRESHOLD-1``: a person's own enabled rule decides: line down for N minutes or more; OEE below the target
  percent for a shift (OEE per ISO 22400-2, see ``rules.kpi``); a PLC change unapproved for N hours; a review waiting
  N hours or more; a critical spare with fewer pieces than its minimum.
* ``ALERT-QUIET-1``: inside the person's quiet hours nothing is sent. The fact is not lost: the worker evaluates
  again and it goes out when quiet hours end if it still holds.
* ``ALERT-DEDUPE-1``: one alert per event per person, ever; and one per person, kind and line within a window, so a
  flapping line is one push, not twenty. ``ALERT-CAP-1``: a daily cap per person (the person's local day).
* ``ALERT-AWAY-1``: the owner is away: the first backup who is present is told instead.
* ``ALERT-ESCALATE-1``: an owner's alert nobody acknowledged within ``escalate_after_minutes`` goes once to the first
  backup who is present. An escalation is never escalated again. Nobody present: "no_backup" is reported.
Quiet hours and the cap apply to escalations too. The policy is the plant's own; there is no external standard that
sets alert thresholds, so the source cited is this module's version.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .kpi import KPI_SOURCE
from .review_routing import Steward, is_away

ALERT_VERSION = "alerting-1.0.0"
ALERT_SOURCE = f"Alerting rules {ALERT_VERSION} (packages/rules/src/rules/alerting.py)"
DEDUPE_WINDOW_MINUTES = 30
DEFAULT_ESCALATE_MINUTES = 15
DEFAULT_DAILY_CAP = 10
MAX_DAILY_CAP = 100

KINDS = ("line_down", "oee_below_target", "unapproved_plc_change", "review_waiting", "critical_spare_below_min")
CHANNELS = ("push", "in_app")
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# kind -> (owner, backup, reviewer) default thresholds; None = the fact carries its own limit; "off" = disabled
_DEFAULTS: dict[str, tuple[Optional[float], Optional[float], Optional[float]]] = {
    "line_down": (30, 60, None),
    "oee_below_target": (65, None, None),
    "unapproved_plc_change": (1, 4, None),
    "review_waiting": (8, 24, 4),
    "critical_spare_below_min": (None, None, None),
}
_NO_THRESHOLD = {"critical_spare_below_min"}
_ROLE_INDEX = {"owner": 0, "backup": 1, "reviewer": 2}
UNITS = {"line_down": "minutes", "oee_below_target": "percent", "unapproved_plc_change": "hours",
         "review_waiting": "hours", "critical_spare_below_min": "pieces"}
SOURCES = {"oee_below_target": f"{ALERT_SOURCE}; OEE: {KPI_SOURCE}"}


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class RuleSpec(_Frozen):
    kind: str
    threshold: Optional[float] = Field(default=None, ge=0, le=100000)
    enabled: bool = True
    channel: Literal["push", "in_app"] = "push"
    quiet_start: Optional[str] = None            # "HH:MM" local; both or neither
    quiet_end: Optional[str] = None
    utc_offset_minutes: int = Field(default=0, ge=-840, le=840)
    escalate_after_minutes: int = Field(default=DEFAULT_ESCALATE_MINUTES, ge=1, le=1440)
    daily_cap: int = Field(default=DEFAULT_DAILY_CAP, ge=1, le=MAX_DAILY_CAP)
    only_machines: Optional[frozenset[str]] = None   # limited to an area (brief 346); None = the whole line

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in KINDS:
            raise ValueError(f"unknown alert kind {v!r}")
        return v

    @field_validator("quiet_start", "quiet_end")
    @classmethod
    def _hhmm(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not _HHMM.match(v):
            raise ValueError("quiet hours are HH:MM, 24 hour")
        return v

    @model_validator(mode="after")
    def _both(self) -> "RuleSpec":
        if (self.quiet_start is None) != (self.quiet_end is None):
            raise ValueError("set both quiet_start and quiet_end, or neither")
        return self


def default_rule(kind: str, role: str) -> RuleSpec:
    """Sensible defaults per role. A reviewer only hears about reviews; an unset threshold means "off"."""
    if kind not in _DEFAULTS:
        raise ValueError(f"unknown alert kind {kind!r}")
    thr = _DEFAULTS[kind][_ROLE_INDEX.get(role, 2)]
    on = thr is not None or (kind in _NO_THRESHOLD and role != "reviewer")
    return RuleSpec(kind=kind, threshold=thr, enabled=on)


class Fact(_Frozen):
    kind: str
    line_id: str
    key: str                                      # stable per event, e.g. "downtime:<uuid>"
    value: float                                  # minutes, percent, hours or pieces, per UNITS
    occurred_at: datetime
    title: str
    detail: str = ""
    limit: Optional[float] = None                 # the spare's minimum
    deep_link: str = ""
    machine_id: Optional[str] = None              # None = about the whole line: every rule hears it


class Person(_Frozen):
    steward: Steward
    rules: list[RuleSpec] = Field(default_factory=list)

    def rule(self, kind: str) -> Optional[RuleSpec]:
        return next((r for r in self.rules if r.kind == kind), None)


class Existing(_Frozen):
    recipient: str
    event_key: str
    kind: str
    line_id: str
    created_at: datetime
    acknowledged: bool = False
    is_escalation: bool = False
    escalated: bool = False                       # an escalation of this alert was already sent
    title: str = ""
    deep_link: str = ""                           # the escalation opens the same incident, review or change


class Send(_Frozen):
    recipient: str
    kind: str
    line_id: str
    event_key: str
    title: str
    detail: str
    deep_link: str
    channel: str
    rule: str
    source: str
    reason_note: str = ""
    escalated_from: Optional[str] = None
    created_at: datetime


class Suppressed(_Frozen):
    recipient: str
    event_key: str
    kind: str
    reason: Literal["duplicate", "duplicate_window", "quiet_hours", "daily_cap", "nobody_present", "no_backup"]
    rule: str


class Plan(_Frozen):
    sends: list[Send] = Field(default_factory=list)
    suppressed: list[Suppressed] = Field(default_factory=list)
    source: str = ALERT_SOURCE


def triggered(rule: RuleSpec, fact: Fact) -> bool:
    if not rule.enabled or rule.kind != fact.kind:
        return False
    if fact.kind == "critical_spare_below_min":
        return fact.limit is not None and fact.value < fact.limit
    if rule.threshold is None:
        return False
    if fact.kind == "oee_below_target":
        return fact.value < rule.threshold
    return fact.value >= rule.threshold


def _local(rule: RuleSpec, at: datetime) -> datetime:
    return at.astimezone(timezone.utc) + timedelta(minutes=rule.utc_offset_minutes)


def _t(v: str) -> time:
    return time(int(v[:2]), int(v[3:]))


def in_quiet_hours(rule: RuleSpec, at: datetime) -> bool:
    if rule.quiet_start is None or rule.quiet_end is None:
        return False
    now, a, b = _local(rule, at).time(), _t(rule.quiet_start), _t(rule.quiet_end)
    if a == b:
        return False
    return a <= now < b if a < b else (now >= a or now < b)


class _State:
    """What was sent before plus what this run adds, so one run never double-sends either."""

    def __init__(self, existing: Sequence[Existing], window_minutes: int = DEDUPE_WINDOW_MINUTES) -> None:
        self.window_minutes = window_minutes
        self.events = list(existing)
        self.sends: list[Send] = []
        self.suppressed: list[Suppressed] = []

    def admit(self, rule: RuleSpec, who: str, kind: str, line_id: str, key: str, now: datetime,
              rule_id: str) -> Optional[str]:
        mine = [e for e in self.events if e.recipient == who]
        if any(e.event_key == key for e in mine):
            return "duplicate"
        window = timedelta(minutes=self.window_minutes)
        if any(e.kind == kind and e.line_id == line_id and not e.is_escalation and timedelta(0) <= now - e.created_at < window
               for e in mine) and not key.endswith("#esc"):
            return "duplicate_window"
        if in_quiet_hours(rule, now):
            return "quiet_hours"
        day = _local(rule, now).date()
        if sum(1 for e in mine if _local(rule, e.created_at).date() == day) >= rule.daily_cap:
            return "daily_cap"
        return None

    def add(self, send: Send) -> None:
        self.sends.append(send)
        self.events.append(Existing(recipient=send.recipient, event_key=send.event_key, kind=send.kind,
                                    line_id=send.line_id, created_at=send.created_at, title=send.title,
                                    deep_link=send.deep_link,
                                    is_escalation=send.escalated_from is not None))

    def hold(self, who: str, key: str, kind: str, reason: str, rule_id: str) -> None:
        self.suppressed.append(Suppressed(recipient=who, event_key=key, kind=kind, reason=reason, rule=rule_id))  # type: ignore[arg-type]


def _present(people: Sequence[Person], role: str, today: date, *, not_user: Optional[str] = None) -> Optional[Person]:
    return next((p for p in people if p.steward.role == role and p.steward.user_id != not_user
                 and not is_away(p.steward, today)), None)


def plan(facts: Sequence[Fact], people: Sequence[Person], existing: Sequence[Existing], now: datetime,
         today: date, *, window_minutes: int = DEDUPE_WINDOW_MINUTES) -> Plan:
    """What to send now. ``today`` is the date used for away ranges (the line's local day). ``window_minutes`` is the
    line's dedupe window (brief 240); the default is the plant-wide 30 minutes."""
    st = _State(existing, window_minutes)
    owner = next((p for p in people if p.steward.role == "owner"), None)
    ordered = sorted(facts, key=lambda f: (f.occurred_at, f.key))
    for f in ordered:
        recipients: list[tuple[Person, str]] = []
        for p in people:
            r = p.rule(f.kind)
            if r is None or not triggered(r, f):
                continue
            if r.only_machines is not None and f.machine_id is not None and f.machine_id not in r.only_machines:
                continue                                  # outside the area this person limited the alert to
            if is_away(p.steward, today):
                if p is owner:
                    cover = _present(people, "backup", today)
                    if cover is None:
                        st.hold(p.steward.user_id, f.key, f.kind, "nobody_present", "ALERT-AWAY-1")
                    else:
                        recipients.append((cover, "covering for owner"))
                continue
            recipients.append((p, ""))
        seen: set[str] = set()
        for p, note in recipients:
            who = p.steward.user_id
            if who in seen:
                continue
            seen.add(who)
            rule = p.rule(f.kind) or default_rule(f.kind, p.steward.role)
            why = st.admit(rule, who, f.kind, f.line_id, f.key, now, "ALERT-THRESHOLD-1")
            if why:
                st.hold(who, f.key, f.kind, why, {"quiet_hours": "ALERT-QUIET-1", "daily_cap": "ALERT-CAP-1"}.get(why, "ALERT-DEDUPE-1"))
                continue
            st.add(Send(recipient=who, kind=f.kind, line_id=f.line_id, event_key=f.key, title=f.title, detail=f.detail,
                        deep_link=f.deep_link, channel=rule.channel, rule="ALERT-THRESHOLD-1",
                        source=SOURCES.get(f.kind, ALERT_SOURCE), reason_note=note, created_at=now))
    _escalate(st, people, owner, now, today)
    return Plan(sends=st.sends, suppressed=st.suppressed)


def _escalate(st: _State, people: Sequence[Person], owner: Optional[Person], now: datetime, today: date) -> None:
    if owner is None:
        return
    acked = {e.event_key.removesuffix("#esc") for e in st.events if e.acknowledged}
    for e in sorted(list(st.events), key=lambda x: (x.created_at, x.event_key)):
        if e.recipient != owner.steward.user_id or e.is_escalation or e.acknowledged or e.escalated:
            continue
        if e.event_key in acked or f"{e.event_key}#esc" in {x.event_key for x in st.events}:
            continue
        rule = owner.rule(e.kind) or default_rule(e.kind, "owner")
        if now - e.created_at < timedelta(minutes=rule.escalate_after_minutes):
            continue
        key = f"{e.event_key}#esc"
        target = _present(people, "backup", today, not_user=e.recipient)
        if target is None:
            st.hold(e.recipient, e.event_key, e.kind, "no_backup", "ALERT-ESCALATE-1")
            continue
        who = target.steward.user_id
        trule = target.rule(e.kind) or default_rule(e.kind, "backup")
        why = st.admit(trule, who, e.kind, e.line_id, key, now, "ALERT-ESCALATE-1")
        if why:
            st.hold(who, key, e.kind, why, "ALERT-QUIET-1" if why == "quiet_hours" else
                    "ALERT-CAP-1" if why == "daily_cap" else "ALERT-ESCALATE-1")
            continue
        mins = int((now - e.created_at).total_seconds() // 60)
        st.add(Send(recipient=who, kind=e.kind, line_id=e.line_id, event_key=key, title="No response: " + (e.title or e.kind.replace("_", " ")),
                    detail=f"The line owner has not responded in {mins} minutes.", deep_link=e.deep_link, channel=trule.channel,
                    rule="ALERT-ESCALATE-1", source=ALERT_SOURCE, escalated_from=e.event_key, created_at=now))
