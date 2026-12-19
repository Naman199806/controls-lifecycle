"""Alarm events from HMI / SCADA journals, the stop suggestion and the KPIs on top of them (brief 282).

* ``save_events``: collector upload. Idempotent: an event already stored (same event_id) is counted as a duplicate.
* ``occurrences`` / ``kpis``: events folded by fixed rules into raise -> ack -> clear, then the ISA-18.2 numbers
  (store.alarm_rules). Windows and row counts are bounded.
* ``suggest_for_stop``: the first-out alarm at a stop's start, with its text, and the reason the trained map gives it
  (if any). Stored once per stop. Nothing is written to the stop or its reasons.
* ``decide``: a person confirms, changes or dismisses it. Confirmed and changed pairs train the map by fixed rules.

Every query runs under the caller's tenant (RLS). Read-only toward plant systems; no alarm is acknowledged from here.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .alarm_rules import (
    AlarmEventRec, AlarmKpis, Occurrence, compute_kpis, first_out, fold_occurrences, generalize_alarm_text,
    normalize_alarm_text, pick_reason,
)
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

SOURCES = ("opcua_ac", "ignition", "factorytalk", "wincc", "csv")
KINDS = ("raised", "acked", "cleared")
MAX_EVENTS_PER_CALL = 5_000
MAX_EVENTS_READ = 50_000
MAX_WINDOW = timedelta(days=31)
LOOKBACK_STANDING = timedelta(days=2)       # also read this much before the window so standing alarms are seen
DECISIONS = ("confirmed", "changed", "dismissed")


@dataclass(frozen=True)
class AlarmEventIn:
    event_id: str
    source: str
    key: str
    kind: str
    ts: datetime
    text: str = ""
    severity: Optional[int] = None
    area: str = ""


@dataclass(frozen=True)
class SaveResult:
    received: int
    saved: int
    duplicates: int


@dataclass(frozen=True)
class Suggestion:
    id: UUID
    stop_id: UUID
    alarm_key: str
    alarm_text: str
    alarm_raised_at: datetime
    suggested_reason_id: Optional[str]
    suggested_reason_label: Optional[str]
    state: str
    final_reason_id: Optional[str]


def _bad(field_name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name})


def _clean(e: AlarmEventIn) -> AlarmEventIn:
    if e.source not in SOURCES:
        raise _bad("source", f"source must be one of {SOURCES}")
    if e.kind not in KINDS:
        raise _bad("kind", f"kind must be one of {KINDS}")
    if not e.key or not e.key.strip():
        raise _bad("key", "an alarm needs a key")
    if not (8 <= len(e.event_id or "") <= 64):
        raise _bad("event_id", "event_id must be 8 to 64 characters")
    if e.ts.tzinfo is None:
        raise _bad("ts", "ts must carry a time zone (UTC)")
    return AlarmEventIn(e.event_id, e.source, e.key.strip()[:200], e.kind, e.ts, (e.text or "")[:300],
                        e.severity if e.severity is None or 0 <= e.severity <= 10000 else None, (e.area or "")[:200])


def save_events(s: TenantSession, machine_id: UUID, events: Sequence[AlarmEventIn]) -> SaveResult:
    if len(events) > MAX_EVENTS_PER_CALL:
        raise _bad("events", f"at most {MAX_EVENTS_PER_CALL} events per call")
    require_visible(s, "machine", machine_id)
    saved = 0
    for e in map(_clean, events):
        saved += execute(s, """
            insert into alarm_event (id, tenant_id, machine_id, event_id, source, alarm_key, kind, ts, alarm_text,
                                     severity, area)
            values (:i, :t, :m, :eid, :src, :key, :kind, :ts, :text, :sev, :area)
            on conflict (tenant_id, machine_id, event_id) do nothing""",
                         i=uuid7(), t=s.tenant_id, m=machine_id, eid=e.event_id, src=e.source, key=e.key, kind=e.kind,
                         ts=e.ts, text=e.text, sev=e.severity, area=e.area)
    return SaveResult(received=len(events), saved=saved, duplicates=len(events) - saved)


def _read(s: TenantSession, machine_id: UUID, lo: datetime, hi: datetime) -> list[AlarmEventRec]:
    rs = rows(s, """select source, alarm_key, kind, ts, alarm_text, severity from alarm_event
                    where machine_id = :m and ts >= :lo and ts < :hi order by ts limit :n""",
              m=machine_id, lo=lo, hi=hi, n=MAX_EVENTS_READ + 1)
    if len(rs) > MAX_EVENTS_READ:
        raise _bad("window", "too many alarm events in that window; use a shorter one")
    return [AlarmEventRec(key=r.alarm_key, kind=r.kind, ts=r.ts, text=r.alarm_text, severity=r.severity,
                          source=r.source) for r in rs]


def occurrences(s: TenantSession, machine_id: UUID, start: datetime, end: datetime) -> list[Occurrence]:
    """Occurrences raised in [start - 2 days, end): the extra days let a standing alarm be seen."""
    require_visible(s, "machine", machine_id)
    if end <= start or end - start > MAX_WINDOW:
        raise _bad("window", f"the window must be positive and at most {MAX_WINDOW.days} days")
    return fold_occurrences(_read(s, machine_id, start - LOOKBACK_STANDING, end))


def kpis(s: TenantSession, machine_id: UUID, start: datetime, end: datetime) -> AlarmKpis:
    return compute_kpis(occurrences(s, machine_id, start, end), start, end)


# ---- stop suggestion --------------------------------------------------------------------------------------------


def _map(r) -> Suggestion:
    return Suggestion(id=r.id, stop_id=r.stop_id, alarm_key=r.alarm_key, alarm_text=r.alarm_text,
                      alarm_raised_at=r.alarm_raised_at, suggested_reason_id=r.suggested_reason_id,
                      suggested_reason_label=r.suggested_reason_label, state=r.state, final_reason_id=r.final_reason_id)


_SUG = ("id, stop_id, alarm_key, alarm_text, alarm_raised_at, suggested_reason_id, suggested_reason_label, state, "
        "final_reason_id")


def get_suggestion(s: TenantSession, stop_id: UUID) -> Optional[Suggestion]:
    r = one_or_none(s, f"select {_SUG} from alarm_suggestion where stop_id = :i", i=stop_id)
    return _map(r) if r else None


def _trained_reason(s: TenantSession, machine_id: UUID, text: str) -> tuple[Optional[str], Optional[str]]:
    """Exact text first, then the text with numbers masked; the fixed rule is store.alarm_rules.pick_reason."""
    for key in dict.fromkeys((normalize_alarm_text(text), generalize_alarm_text(text))):
        if not key:
            continue
        rs = rows(s, """select reason_id, reason_label, confirmed_count from alarm_reason_map
                        where machine_id = :m and text_key = :k""", m=machine_id, k=key)
        counts = {r.reason_id: r.confirmed_count for r in rs}
        rid = pick_reason(counts)
        if rid:
            return rid, next(r.reason_label for r in rs if r.reason_id == rid)
    return None, None


def suggest_for_stop(s: TenantSession, stop_id: UUID) -> Optional[Suggestion]:
    """The stored suggestion, or one made now from the first-out alarm. None when no alarm fits the stop."""
    require_visible(s, "downtime_event", stop_id)
    existing = get_suggestion(s, stop_id)
    if existing is not None:
        return existing
    stop = one_or_none(s, "select machine_id, started_at from downtime_event where id = :i", i=stop_id)
    if stop.machine_id is None:
        return None
    lo = stop.started_at - LOOKBACK_STANDING
    occs = fold_occurrences(_read(s, stop.machine_id, lo, stop.started_at + timedelta(minutes=1)))
    hit = first_out(occs, stop.started_at)
    if hit is None:
        return None
    rid, label = _trained_reason(s, stop.machine_id, hit.text)
    r = one_or_none(s, f"""
        insert into alarm_suggestion (id, tenant_id, stop_id, machine_id, alarm_key, alarm_text, alarm_raised_at,
                                      suggested_reason_id, suggested_reason_label)
        values (:i, :t, :stop, :m, :key, :text, :at, :rid, :label)
        on conflict (tenant_id, stop_id) do update set stop_id = excluded.stop_id
        returning {_SUG}""",
                      i=uuid7(), t=s.tenant_id, stop=stop_id, m=stop.machine_id, key=hit.key, text=hit.text,
                      at=hit.raised_at, rid=rid, label=label)
    return _map(r)


def _train(s: TenantSession, machine_id: UUID, text: str, reason_id: str, reason_label: str) -> None:
    for key in dict.fromkeys((normalize_alarm_text(text), generalize_alarm_text(text))):
        if key:
            execute(s, """
                insert into alarm_reason_map (id, tenant_id, machine_id, text_key, reason_id, reason_label)
                values (:i, :t, :m, :k, :rid, :label)
                on conflict (tenant_id, machine_id, text_key, reason_id) do update
                  set confirmed_count = alarm_reason_map.confirmed_count + 1, reason_label = excluded.reason_label,
                      last_confirmed = now()""",
                    i=uuid7(), t=s.tenant_id, m=machine_id, k=key, rid=reason_id, label=reason_label)


def decide(s: TenantSession, stop_id: UUID, decision: str, *, reason_id: Optional[str] = None,
           reason_label: Optional[str] = None, user_id: Optional[UUID] = None) -> Suggestion:
    """confirmed = keep the suggested reason; changed = the person gave another one; dismissed = not this alarm.
    Confirmed and changed train the map. A suggestion is decided once."""
    if decision not in DECISIONS:
        raise _bad("decision", f"decision must be one of {DECISIONS}")
    cur = one_or_none(s, f"select {_SUG}, machine_id, suggested_reason_label as sl from alarm_suggestion "
                         "where stop_id = :i for update", i=stop_id)
    if cur is None:
        raise StoreNotFound(f"no alarm suggestion for stop {stop_id}", details={"stop_id": str(stop_id)})
    if cur.state != "pending":
        raise StoreInvalidInput("this suggestion was already decided", details={"field": "state", "state": cur.state})
    final_id = final_label = None
    if decision == "confirmed":
        if not cur.suggested_reason_id:
            raise _bad("decision", "there is no suggested reason to confirm; choose one instead (changed)")
        final_id, final_label = cur.suggested_reason_id, cur.sl
    elif decision == "changed":
        if not reason_id or not reason_label:
            raise _bad("reason_id", "a changed decision needs reason_id and reason_label")
        final_id, final_label = reason_id[:80], reason_label[:200]
    if final_id:
        _train(s, cur.machine_id, cur.alarm_text, final_id, final_label)
    r = one_or_none(s, f"""update alarm_suggestion set state = :st, final_reason_id = :fid, decided_by = :u,
                           decided_at = now() where stop_id = :i returning {_SUG}""",
                    st=decision, fid=final_id, u=user_id, i=stop_id)
    return _map(r)


__all__ = ["AlarmEventIn", "DECISIONS", "MAX_EVENTS_PER_CALL", "SOURCES", "SaveResult", "Suggestion", "decide",
           "get_suggestion", "kpis", "occurrences", "save_events", "suggest_for_stop"]
