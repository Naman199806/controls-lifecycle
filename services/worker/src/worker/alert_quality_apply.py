"""Alerts people trust (brief 240): turn ``rules.alerting``'s plan into what is stored, using ``rules.alert_quality``.

Pure functions, no database and no clock of their own, so the worker job stays thin and these are easy to test:

* ``apply_quality``      drop sends the line has muted, hold sends inside quiet hours by shift, and collect the fires to log
                         (a fire that repeats inside the dedupe window is added to the open alert's count, not sent again).
* ``line_settings``      a stored row -> validated ``LineSettings`` (a bad row falls back to the defaults, never a crash).
* ``threshold_for``      the number the alert was compared with, for "every alert says why".
Read-only toward plant systems: these are our own notifications.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Sequence
from uuid import UUID

from rules import alert_quality as aq
from rules import alerting

log = logging.getLogger("worker.alert_quality")


def line_settings(row: Any) -> aq.LineSettings:
    """Validated settings for one line (``None`` = defaults)."""
    if row is None:
        return aq.LineSettings()
    try:
        return aq.LineSettings(
            dedupe_window_minutes=row.dedupe_window_minutes, chatter_limit_per_hour=row.chatter_limit_per_hour,
            manager_escalate_minutes=row.manager_escalate_minutes, utc_offset_minutes=row.utc_offset_minutes,
            thresholds={k: float(v) for k, v in (row.thresholds or {}).items()},
            quiet_windows=[aq.QuietWindow(shift=w["shift"], start=w["start"], end=w["end"]) for w in (row.quiet_windows or [])])
    except (ValueError, KeyError, TypeError) as exc:
        log.warning("alert line settings ignored: %s", exc)
        return aq.LineSettings()


def to_mutes(mute_rows: Sequence[Any]) -> list[aq.Mute]:
    return [aq.Mute(kind=m.kind, line_id=str(m.line_id), until=m.muted_until, reason=m.reason, by=str(m.muted_by))
            for m in mute_rows]


def threshold_for(inputs: Any, settings: Mapping[str, aq.LineSettings], recipient: str, line_id: str, kind: str, fact: Any) -> float | None:
    """What the alert was compared with: the person's saved rule, else the line's setting, else the role default."""
    if kind == "critical_spare_below_min":
        return None if fact is None else fact.limit
    for r in inputs.rules:
        if str(r.user_id) == recipient and str(r.line_id) == line_id and r.kind == kind:
            return r.threshold
    line = settings.get(line_id)
    if line is not None and kind in line.thresholds:
        return line.thresholds[kind]
    role = next((x.role for x in inputs.stewards if str(x.user_id) == recipient and str(x.line_id) == line_id), "reviewer")
    return alerting.default_rule(kind, role).threshold


@dataclass
class FirePlan:
    line_id: UUID
    kind: str
    fact_key: str
    fired_at: datetime
    machine_id: UUID | None
    muted: bool = False
    bump_recipients: list[UUID] = field(default_factory=list)


@dataclass
class Applied:
    sends: list[alerting.Send]
    fires: list[FirePlan]
    muted: int = 0
    quiet_held: int = 0


def apply_quality(plan: alerting.Plan, inputs: Any, settings: Mapping[str, aq.LineSettings],
                  mutes: Sequence[aq.Mute], now: datetime, absorbed: Mapping[str, set[str]] | None = None) -> Applied:
    """ALERT-MUTE-1 and ALERT-QUIET-2 on top of the person-level plan; ALERT-GROUP-1 bookkeeping for the fire log."""
    facts = {f.key: f for f in inputs.facts}
    fires: dict[str, FirePlan] = {}
    kept: list[alerting.Send] = []
    muted = quiet = 0

    def fire_for(key: str, line_id: str, kind: str) -> FirePlan | None:
        f = facts.get(key)
        if f is None:
            return None
        if key not in fires:
            fires[key] = FirePlan(line_id=f.line_id, kind=kind, fact_key=key, fired_at=f.occurred_at, machine_id=f.machine_id,
                                  muted=aq.active_mute(mutes, kind, line_id, now) is not None)
        return fires[key]

    absorbed = absorbed or {}
    for send in plan.sends:
        if send.recipient in absorbed.get(send.event_key, ()):  # already counted on an open alert: not a new one
            continue
        if send.escalated_from is not None:                      # an escalation to the backup is about an alert already sent
            kept.append(send)
            continue
        fp = fire_for(send.event_key, send.line_id, send.kind)
        if fp is not None and fp.muted:
            muted += 1                                          # shown as muted on the line, never silently gone
            continue
        st = settings.get(send.line_id) or aq.LineSettings()
        if aq.quiet_shift(st.quiet_windows, now, st.utc_offset_minutes) is not None:
            quiet += 1                                          # held: it goes out when quiet hours end if it still holds
            continue
        kept.append(send)
    for h in plan.suppressed:
        if h.reason != "duplicate_window":
            continue
        f = facts.get(h.event_key)
        if f is None or h.recipient in absorbed.get(h.event_key, ()):
            continue
        fp = fire_for(h.event_key, str(f.line_id), h.kind)
        if fp is not None and not fp.muted:
            try:
                fp.bump_recipients.append(UUID(h.recipient))
            except ValueError:
                continue
    return Applied(sends=kept, fires=sorted(fires.values(), key=lambda x: (x.fired_at, x.fact_key)), muted=muted, quiet_held=quiet)
