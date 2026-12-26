"""Fault knowledge that compounds (brief 242): "last time this happened, here is what fixed it".

Two fixed rules, both pure (no clock, no I/O, no LLM) and both citing the record they rest on.

Matching, in this order. A past fix gets the FIRST rule that applies to it; the panel shows the best matches first
(rule order, then the newest fix), at most ``MAX_PANEL`` (3):

1. ``machine_code``: the same machine and the same fault code ("SRVO-062" = "srvo 062").
2. ``model_code``: the same model (nameplate, case-insensitive) with the same fault code, on another machine.
3. ``alarm_text``: the same alarm text once normalised (lower case, punctuation and spacing folded), when it is at
   least two words or ``MIN_ALARM_CHARS`` characters, so "Fault" alone never matches.

A fix with nothing written (no cause and no fix text) is never shown, and neither is the subject's own ticket. Every
match carries ``why`` in plain words, so a person sees why it was offered.

Repeat faults: the same fault (machine + code, or machine + alarm text when there is no code) that came back
within ``REPEAT_DAYS`` (30) days after its previous fix. The last fix "held" once ``REPEAT_DAYS`` have passed with no
new occurrence, is "watching" before that, and is "unfixed" while the latest occurrence has no fix yet.

Nothing here ranks causes, says a part is right, or says a part is safe to install: it finds what the plant's own
people wrote down and shows it with its source.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Optional, Sequence

METHOD_VERSION = "fault-match-2026-12"
MAX_PANEL = 3
REPEAT_DAYS = 30
LOOKBACK_DAYS = 90
MIN_ALARM_CHARS = 12
RULES = ("machine_code", "model_code", "alarm_text")
Rule = Literal["machine_code", "model_code", "alarm_text"]
LastFix = Literal["held", "watching", "unfixed"]

_ALNUM = re.compile(r"[^A-Z0-9]")
_WORDS = re.compile(r"[a-z0-9]+")


def normalise_code(code: Optional[str]) -> Optional[str]:
    """Letters and digits only, upper case: "SRVO-062", "srvo 062" and "SRVO062" are one code."""
    if not code:
        return None
    out = _ALNUM.sub("", code.upper())
    return out or None


def normalise_alarm(text: Optional[str]) -> Optional[str]:
    """Lower case words joined by one space. None when it is too short to mean anything."""
    if not text:
        return None
    words = _WORDS.findall(text.lower())
    out = " ".join(words)
    if len(words) < 2 and len(out) < MIN_ALARM_CHARS:
        return None
    return out


def _model(model: Optional[str]) -> Optional[str]:
    out = " ".join((model or "").lower().split())
    return out or None


@dataclass(frozen=True)
class FixRecord:
    """What a closed ticket's people wrote down about one fix."""
    id: str
    ticket_id: str
    machine_id: Optional[str]
    model: Optional[str]
    fault_code: Optional[str]
    alarm_text: Optional[str]
    cause: str
    fix_text: str
    parts: tuple[str, ...]
    minutes: Optional[int]
    fixed_by: str
    fixed_at: datetime
    href: str


@dataclass(frozen=True)
class Subject:
    """The stop, alarm, ticket or machine the panel is open on."""
    machine_id: Optional[str]
    model: Optional[str]
    fault_code: Optional[str]
    alarm_text: Optional[str]
    ticket_id: Optional[str] = None


@dataclass(frozen=True)
class Match:
    fix: FixRecord
    rule: Rule
    why: str


def _rule_for(subject: Subject, fix: FixRecord) -> Optional[tuple[Rule, str]]:
    code = normalise_code(subject.fault_code)
    if code and normalise_code(fix.fault_code) == code:
        if subject.machine_id and fix.machine_id == subject.machine_id:
            return "machine_code", f"Same machine, same fault code {subject.fault_code.strip()}"
        model = _model(subject.model)
        if model and _model(fix.model) == model:
            return "model_code", f"Same model ({subject.model.strip()}), same fault code {subject.fault_code.strip()}"
    alarm = normalise_alarm(subject.alarm_text)
    if alarm and normalise_alarm(fix.alarm_text) == alarm:
        return "alarm_text", "Same alarm text"
    return None


def match_all(subject: Subject, fixes: Sequence[FixRecord]) -> list[Match]:
    """Every past fix that matches, best rule first, then newest (brief 344 counts how often; the panel shows 3)."""
    found: list[Match] = []
    for f in fixes:
        if subject.ticket_id is not None and f.ticket_id == subject.ticket_id:
            continue
        if not (f.fix_text or "").strip() and not (f.cause or "").strip():
            continue
        hit = _rule_for(subject, f)
        if hit:
            found.append(Match(fix=f, rule=hit[0], why=hit[1]))
    found.sort(key=lambda m: (RULES.index(m.rule), -m.fix.fixed_at.timestamp(), m.fix.id))
    return found


def match_fixes(subject: Subject, fixes: Sequence[FixRecord], *, limit: int = MAX_PANEL) -> list[Match]:
    """Up to ``limit`` (never more than 3) past fixes for this subject, best rule first, then newest."""
    return match_all(subject, fixes)[:max(0, min(limit, MAX_PANEL))]


# ---- repeat faults ----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Occurrence:
    """One time a fault stopped something, with when it was fixed (None while it is not)."""
    id: str
    machine_id: Optional[str]
    line_id: Optional[str]
    fault_code: Optional[str]
    alarm_text: Optional[str]
    label: str
    occurred_at: datetime
    fixed_at: Optional[datetime]
    href: str


@dataclass(frozen=True)
class RepeatFault:
    machine_id: Optional[str]
    line_id: Optional[str]
    fault_code: Optional[str]
    alarm_text: Optional[str]
    times: int
    recurrences: int                  # times it came back within REPEAT_DAYS of the previous fix
    days_between: list[float]         # previous fix to the next occurrence, for each recurrence
    last_fix: LastFix
    last_occurred_at: datetime
    occurrences: tuple[Occurrence, ...]


def _key(o: Occurrence) -> Optional[tuple[str, str, str]]:
    code = normalise_code(o.fault_code)
    if code:
        return (o.machine_id or "", "code", code)
    alarm = normalise_alarm(o.alarm_text)
    return (o.machine_id or "", "alarm", alarm) if alarm else None


def repeat_faults(occurrences: Sequence[Occurrence], *, now: datetime, window_days: int = REPEAT_DAYS,
                  lookback_days: int = LOOKBACK_DAYS) -> list[RepeatFault]:
    """Faults that came back within ``window_days`` of their previous fix, among occurrences of the last ``lookback_days``.

    Most recurrences first, then the latest occurrence, then the machine, so the same input gives the same list.
    """
    since = now - timedelta(days=lookback_days)
    window = timedelta(days=window_days)
    groups: dict[tuple[str, str, str], list[Occurrence]] = defaultdict(list)
    for o in occurrences:
        k = _key(o)
        if k and o.occurred_at >= since:
            groups[k].append(o)
    out: list[RepeatFault] = []
    for items in groups.values():
        items.sort(key=lambda o: (o.occurred_at, o.id))
        gaps: list[float] = []
        for prev, nxt in zip(items, items[1:]):
            if prev.fixed_at is None:
                continue
            gap = nxt.occurred_at - prev.fixed_at
            if timedelta(0) <= gap <= window:
                gaps.append(round(gap.total_seconds() / 86400, 2))
        if not gaps:
            continue
        last = items[-1]
        if last.fixed_at is None:
            state: LastFix = "unfixed"
        elif now - last.fixed_at >= window:
            state = "held"
        else:
            state = "watching"
        out.append(RepeatFault(
            machine_id=last.machine_id, line_id=last.line_id, fault_code=last.fault_code, alarm_text=last.alarm_text,
            times=len(items), recurrences=len(gaps), days_between=gaps, last_fix=state, last_occurred_at=last.occurred_at,
            occurrences=tuple(items)))
    out.sort(key=lambda r: (-r.recurrences, -r.last_occurred_at.timestamp(), r.machine_id or "", r.fault_code or ""))
    return out
