"""Alerts people trust (brief 240): dedupe, chattering, acknowledge and escalate, quiet hours, mutes, health. Deterministic.

This is alarm management applied to Racklore's own notifications, not to plant alarms (read-only toward plant systems).
The ideas come from ANSI/ISA-18.2 and EEMUA 191: keep the rate per operator manageable, find chattering alarms, and
find standing ones. The numbers are the plant's own defaults, set below and changeable per line; there is no external
standard that fixes them, so the source cited is this module's version.

* ``ALERT-GROUP-1``     the same rule on the same line and machine within the window is one alert with a count.
* ``ALERT-CHATTER-1``   more than N fires in the last hour: the rule is flagged as chattering.
* ``ALERT-ACK-1``       open -> acknowledged -> resolved, forward only.
* ``ALERT-ESCALATE-2``  an open alert past its time goes once to the owner's manager; acknowledged, resolved or muted
                        alerts never do.
* ``ALERT-QUIET-2``     quiet windows by shift in the line's local time, across midnight.
* ``ALERT-MUTE-1``      a mute needs a reason and an end (at most 30 days) and is audited; a muted rule shows as muted.
* ``ALERT-HEALTH-1``    alerts per person per hour, the ten noisiest rules, chattering rules, standing alerts (open > 24 h).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Literal, Mapping, Optional, Sequence

VERSION = "alert-quality-1.0.0"
SOURCE = (f"Alert quality rules {VERSION} (packages/rules/src/rules/alert_quality.py); "
          "alarm-management ideas from ANSI/ISA-18.2 and EEMUA 191 applied to Racklore's own alerts")

DEFAULT_DEDUPE_MINUTES = 30
MAX_DEDUPE_MINUTES = 24 * 60
DEFAULT_CHATTER_PER_HOUR = 5
TARGET_PER_PERSON_HOUR = 6.0          # about one alert every ten minutes is the most a person can act on
STANDING_HOURS = 24
DEFAULT_MANAGER_ESCALATE_MINUTES = 60
MAX_MUTE_DAYS = 30
MAX_HEALTH_HOURS = 24 * 30
TOP_NOISIEST = 10

KINDS = ("line_down", "oee_below_target", "unapproved_plc_change", "review_waiting", "critical_spare_below_min")
LABELS = {"line_down": "Line down", "oee_below_target": "OEE below target", "unapproved_plc_change": "PLC change not approved",
          "review_waiting": "Review waiting", "critical_spare_below_min": "Critical spare below minimum"}
UNITS = {"line_down": "minute", "oee_below_target": "percent", "unapproved_plc_change": "hour",
         "review_waiting": "hour", "critical_spare_below_min": "piece"}
STATES = ("open", "acknowledged", "resolved")
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def tune_link(kind: str, line_id: Optional[str] = None) -> str:
    return f"/alerts/settings?kind={kind}" + (f"&line={line_id}" if line_id else "")


# ---- dedupe and group ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Fire:
    """One raw rule hit."""
    kind: str
    line_id: str
    machine_id: Optional[str]
    at: datetime
    key: str


@dataclass(frozen=True)
class Group:
    kind: str
    line_id: str
    machine_id: Optional[str]
    first_at: datetime
    last_at: datetime
    count: int
    keys: tuple[str, ...]


def group_fires(fires: Sequence[Fire], window_minutes: int = DEFAULT_DEDUPE_MINUTES) -> list[Group]:
    """ALERT-GROUP-1. A group runs from its first fire; a fire a full window or more later starts the next one."""
    if not 1 <= window_minutes <= MAX_DEDUPE_MINUTES:
        raise ValueError(f"window must be between 1 and {MAX_DEDUPE_MINUTES} minutes")
    window = timedelta(minutes=window_minutes)
    by_subject: dict[tuple[str, str, Optional[str]], list[Fire]] = {}
    for f in fires:
        by_subject.setdefault((f.kind, f.line_id, f.machine_id), []).append(f)
    out: list[Group] = []
    for (kind, line, machine), items in by_subject.items():
        current: list[Fire] = []
        for f in sorted(items, key=lambda x: (_aware(x.at), x.key)):
            if current and _aware(f.at) - _aware(current[0].at) >= window:
                out.append(_group(kind, line, machine, current))
                current = []
            current.append(f)
        if current:
            out.append(_group(kind, line, machine, current))
    return sorted(out, key=lambda g: (g.first_at, g.kind, g.line_id, g.machine_id or ""))


def _group(kind: str, line: str, machine: Optional[str], items: Sequence[Fire]) -> Group:
    return Group(kind=kind, line_id=line, machine_id=machine, first_at=items[0].at, last_at=items[-1].at,
                 count=len(items), keys=tuple(i.key for i in items))


# ---- chattering ------------------------------------------------------------------------------------

def fires_in_last_hour(times: Sequence[datetime], now: datetime) -> int:
    start, end = _aware(now) - timedelta(hours=1), _aware(now)
    return sum(1 for t in times if start < _aware(t) <= end)


def is_chattering(times: Sequence[datetime], now: datetime, limit_per_hour: int = DEFAULT_CHATTER_PER_HOUR) -> bool:
    """ALERT-CHATTER-1: more than ``limit_per_hour`` fires in the last hour."""
    if limit_per_hour < 1:
        raise ValueError("the chatter limit must be at least 1 per hour")
    return fires_in_last_hour(times, now) > limit_per_hour


# ---- acknowledge and escalate ----------------------------------------------------------------------

@dataclass(frozen=True)
class EscalationInput:
    state: str
    created_at: datetime
    escalated_at: Optional[datetime]
    after_minutes: int
    muted: bool = False


def should_escalate(e: EscalationInput, now: datetime) -> bool:
    """ALERT-ESCALATE-2: open, not muted, never escalated before, and past its time."""
    if not 1 <= e.after_minutes <= 1440 * 7:
        raise ValueError("escalate-after must be between 1 minute and 7 days")
    if e.state != "open" or e.escalated_at is not None or e.muted:
        return False
    return _aware(now) - _aware(e.created_at) >= timedelta(minutes=e.after_minutes)


def next_state(state: str, action: Literal["acknowledge", "resolve"] | str) -> str:
    """ALERT-ACK-1: open -> acknowledged -> resolved. Repeating the same step is harmless; going back is refused."""
    if state not in STATES:
        raise ValueError(f"unknown state {state!r}")
    if action == "acknowledge":
        if state == "resolved":
            raise ValueError("a resolved alert cannot be acknowledged")
        return "acknowledged"
    if action == "resolve":
        return "resolved"
    raise ValueError(f"unknown action {action!r}")


# ---- quiet hours by shift --------------------------------------------------------------------------

@dataclass(frozen=True)
class QuietWindow:
    shift: str
    start: str
    end: str

    def __post_init__(self) -> None:
        if not self.shift.strip() or len(self.shift) > 40:
            raise ValueError("a quiet window needs a shift name (at most 40 characters)")
        if not _HHMM.match(self.start) or not _HHMM.match(self.end):
            raise ValueError("quiet hours are HH:MM, 24 hour")


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def quiet_shift(windows: Sequence[QuietWindow], at: datetime, utc_offset_minutes: int = 0) -> Optional[str]:
    """ALERT-QUIET-2: the shift whose quiet window holds ``at`` (line-local time), or None. End is exclusive."""
    local = _aware(at).astimezone(timezone.utc) + timedelta(minutes=utc_offset_minutes)
    now = local.hour * 60 + local.minute
    for w in windows:
        a, b = _minutes(w.start), _minutes(w.end)
        if a == b:
            continue
        if (a <= now < b) if a < b else (now >= a or now < b):
            return w.shift
    return None


# ---- mutes -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Mute:
    kind: Optional[str]            # None = every rule on the line
    line_id: str
    until: datetime
    reason: str
    by: str


@dataclass(frozen=True)
class MuteAudit:
    action: str
    kind: Optional[str]
    line_id: str
    actor: str
    reason: str
    at: datetime
    until: Optional[datetime]


def active_mute(mutes: Sequence[Mute], kind: str, line_id: str, now: datetime) -> Optional[Mute]:
    """ALERT-MUTE-1: the mute that covers this rule on this line right now, if any."""
    for m in sorted(mutes, key=lambda x: _aware(x.until), reverse=True):
        if m.line_id == line_id and m.kind in (None, kind) and _aware(m.until) > _aware(now):
            return m
    return None


def validate_mute(*, reason: str, until: datetime, now: datetime) -> list[str]:
    errors: list[str] = []
    r = (reason or "").strip()
    if len(r) < 3:
        errors.append("a mute needs a reason (at least 3 characters)")
    elif len(r) > 200:
        errors.append("the reason must be at most 200 characters")
    if until.tzinfo is None:
        errors.append("the end time must include a timezone")
        return errors
    if until <= now:
        errors.append("a mute must end in the future")
    elif until - now > timedelta(days=MAX_MUTE_DAYS):
        errors.append(f"a mute lasts at most {MAX_MUTE_DAYS} days")
    return errors


def mute_label(m: Mute) -> str:
    until = _aware(m.until).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"Muted until {until}: {m.reason}"


def mute_audit(action: str, m: Mute, at: datetime) -> MuteAudit:
    if action not in ("mute", "unmute"):
        raise ValueError(f"unknown mute action {action!r}")
    return MuteAudit(action=action, kind=m.kind, line_id=m.line_id, actor=m.by, reason=m.reason, at=at, until=m.until)


# ---- every alert says why --------------------------------------------------------------------------

@dataclass(frozen=True)
class Why:
    text: str
    rule_id: str
    value: float
    threshold: Optional[float]
    link: str
    tune_link: str


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def _amount(kind: str, v: float) -> str:
    unit = UNITS[kind]
    return f"{_num(v)} {unit if v == 1 else unit + 's'}" if unit != "percent" else f"{_num(v)} percent"


def why(kind: str, value: float, threshold: Optional[float], *, rule_id: str, link: str, line_id: Optional[str] = None) -> Why:
    """The rule, the number that tripped it, the threshold and where to look."""
    if kind not in LABELS:
        raise ValueError(f"unknown alert kind {kind!r}")
    got = _amount(kind, value)
    if threshold is None:
        text = f"{LABELS[kind]}: {got}. Rule {rule_id}."
    elif kind in ("oee_below_target", "critical_spare_below_min"):
        text = f"{LABELS[kind]}: {got} is below the threshold of {_amount(kind, threshold)}. Rule {rule_id}."
    else:
        text = f"{LABELS[kind]}: {got} reached the threshold of {_amount(kind, threshold)}. Rule {rule_id}."
    return Why(text=text, rule_id=rule_id, value=value, threshold=threshold, link=link, tune_link=tune_link(kind, line_id)
               if line_id else tune_link(kind))


# ---- per-line settings -----------------------------------------------------------------------------

@dataclass(frozen=True)
class LineSettings:
    dedupe_window_minutes: int = DEFAULT_DEDUPE_MINUTES
    chatter_limit_per_hour: int = DEFAULT_CHATTER_PER_HOUR
    manager_escalate_minutes: int = DEFAULT_MANAGER_ESCALATE_MINUTES
    utc_offset_minutes: int = 0
    thresholds: Mapping[str, float] = field(default_factory=dict)
    quiet_windows: Sequence[QuietWindow] = ()

    def __post_init__(self) -> None:
        if not 1 <= self.dedupe_window_minutes <= MAX_DEDUPE_MINUTES:
            raise ValueError("dedupe window must be between 1 minute and 24 hours")
        if not 1 <= self.chatter_limit_per_hour <= 600:
            raise ValueError("chatter limit must be between 1 and 600 per hour")
        if not 1 <= self.manager_escalate_minutes <= 1440 * 7:
            raise ValueError("manager escalation must be between 1 minute and 7 days")
        if not -840 <= self.utc_offset_minutes <= 840:
            raise ValueError("utc offset must be between -840 and 840 minutes")
        for k, v in self.thresholds.items():
            if k not in KINDS:
                raise ValueError(f"unknown alert kind {k!r}")
            if not 0 <= v <= 100000:
                raise ValueError("a threshold must be between 0 and 100000")
        if len(self.quiet_windows) > 6:
            raise ValueError("at most 6 quiet windows per line")


# ---- health ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class HealthEvent:
    id: str
    recipient: str
    kind: str
    line_id: str
    count: int
    state: str
    created_at: datetime
    last_fired_at: datetime


@dataclass(frozen=True)
class PersonLoad:
    user: str
    alerts: int
    per_hour: float
    over_target: bool


@dataclass(frozen=True)
class Noisy:
    kind: str
    line_id: str
    label: str
    count: int
    tune_link: str


@dataclass(frozen=True)
class Chattering:
    kind: str
    line_id: str
    label: str
    fires_last_hour: int
    tune_link: str


@dataclass(frozen=True)
class Standing:
    id: str
    kind: str
    line_id: str
    label: str
    recipient: str
    open_hours: float
    tune_link: str


@dataclass(frozen=True)
class Health:
    window_hours: int
    target_per_hour: float
    people: list[PersonLoad]
    noisiest: list[Noisy]
    chattering: list[Chattering]
    standing: list[Standing]
    source: str = SOURCE


def health(events: Sequence[HealthEvent], fires: Sequence[Fire], now: datetime, *, window_hours: int = 24,
           chatter_limit: int = DEFAULT_CHATTER_PER_HOUR) -> Health:
    """ALERT-HEALTH-1 for whatever slice of events (a line or the plant) the caller passes in."""
    if not 1 <= window_hours <= MAX_HEALTH_HOURS:
        raise ValueError(f"window must be between 1 and {MAX_HEALTH_HOURS} hours")
    now = _aware(now)
    since = now - timedelta(hours=window_hours)
    inside = [e for e in events if _aware(e.last_fired_at) >= since or _aware(e.created_at) >= since]

    per_user: dict[str, int] = {}
    for e in inside:
        per_user[e.recipient] = per_user.get(e.recipient, 0) + max(1, e.count)
    people = sorted((PersonLoad(user=u, alerts=n, per_hour=n / window_hours, over_target=n / window_hours > TARGET_PER_PERSON_HOUR)
                     for u, n in per_user.items()), key=lambda p: (-p.alerts, p.user))

    per_rule: dict[tuple[str, str], int] = {}
    for e in inside:
        per_rule[(e.kind, e.line_id)] = per_rule.get((e.kind, e.line_id), 0) + max(1, e.count)
    noisiest = [Noisy(kind=k, line_id=ln, label=LABELS.get(k, k), count=n, tune_link=tune_link(k, ln))
                for (k, ln), n in sorted(per_rule.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_NOISIEST]]

    by_rule: dict[tuple[str, str], list[datetime]] = {}
    for f in fires:
        by_rule.setdefault((f.kind, f.line_id), []).append(f.at)
    chatter = [Chattering(kind=k, line_id=ln, label=LABELS.get(k, k), fires_last_hour=fires_in_last_hour(ts, now),
                          tune_link=tune_link(k, ln))
               for (k, ln), ts in by_rule.items() if is_chattering(ts, now, chatter_limit)]
    chatter.sort(key=lambda c: (-c.fires_last_hour, c.kind, c.line_id))

    standing = []
    for e in events:
        hours = (now - _aware(e.created_at)).total_seconds() / 3600
        if e.state == "open" and hours > STANDING_HOURS:
            standing.append(Standing(id=e.id, kind=e.kind, line_id=e.line_id, label=LABELS.get(e.kind, e.kind),
                                     recipient=e.recipient, open_hours=hours, tune_link=tune_link(e.kind, e.line_id)))
    standing.sort(key=lambda s: (-s.open_hours, s.id))
    return Health(window_hours=window_hours, target_per_hour=TARGET_PER_PERSON_HOUR, people=people, noisiest=noisiest,
                  chattering=chatter, standing=standing)
