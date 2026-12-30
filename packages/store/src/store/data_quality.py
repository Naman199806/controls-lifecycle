"""Data you can trust (brief 214): the raw material for the data-quality checks, and who hears about a frozen tag.

The checks are fixed rules in ``rules.data_quality``; this module only reads what they need (the line's mapped
signals, their recent raw values with the time each arrived, the collector clock, the derived stops) and finds the
Controls team to notify. Nothing is stored for the checks themselves: they are worked out from ``connection_signal``
when the page opens and by the worker, so there is nothing to go stale.

Every query runs under the caller's tenant (RLS). Reads are bounded (``MAX_SAMPLES``). Read-only toward plant
systems: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import one_or_none, rows
from .connections import ConnectionGap, _json, kept_from, line_gaps
from .errors import StoreNotFound
from .notification_events import EventIn, emit
from .session import ServiceSession, TenantSession

MAX_SAMPLES = 200_000
MAX_STOPS = 5_000
TEAM_NAME = "controls"


@dataclass(frozen=True)
class MappedSignal:
    connection_id: UUID
    address: str
    machine_id: UUID
    machine_name: Optional[str]
    role: str
    params: dict[str, Any]


@dataclass(frozen=True)
class RawSample:
    connection_id: UUID
    address: str
    ts: datetime
    value: Any                              # a number, text, or None (the source said Bad / Uncertain)
    received_at: datetime


@dataclass(frozen=True)
class StopRow:
    id: UUID
    machine_id: UUID
    started_at: datetime
    ended_at: datetime
    reason_code: Optional[str]


@dataclass(frozen=True)
class ClockFact:
    """What is known about one source's clock (brief 366)."""
    label: str
    addresses: tuple[str, ...]
    verdict: str
    offset_s: Optional[float]
    hint: Optional[str]
    corrected_s: Optional[float]            # the correction that applies now, if any


@dataclass(frozen=True)
class LineInputs:
    line_id: UUID
    line_name: str
    plant_id: UUID
    connection_ids: tuple[UUID, ...]
    signals: tuple[MappedSignal, ...]
    samples: tuple[RawSample, ...]
    stops: tuple[StopRow, ...]
    drift_seconds: Optional[float]
    truncated: bool = False
    connection_labels: dict[str, str] = field(default_factory=dict)
    link_gaps: tuple[ConnectionGap, ...] = ()
    clocks: tuple[ClockFact, ...] = ()
    kept_from: Optional[datetime] = None   # raw values before this were removed (brief 376)


def line_inputs(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> LineInputs:
    """The mapped signals of the line's live connections and their raw values in [start, end), oldest first."""
    ln = one_or_none(s, "select id, name, plant_id from line where id = :l", l=line_id)
    if ln is None:
        raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
    conns = rows(s, "select id, endpoint_label, health from connection where line_id = :l and status = 'on' "
                    "order by created_at, id", l=line_id)
    ids = [c.id for c in conns]
    signals: list[MappedSignal] = []
    samples: list[RawSample] = []
    truncated = False
    if ids:
        for r in rows(s, "select m.connection_id, m.address, m.machine_id, mc.name as machine_name, m.role, m.params "
                         "from signal_map m left join machine mc on mc.id = m.machine_id "
                         "where m.connection_id = any(:ids) order by m.connection_id, m.address limit 2000",
                      ids=ids):
            signals.append(MappedSignal(r.connection_id, r.address, r.machine_id, r.machine_name, r.role,
                                        _json(r.params, {})))
        addrs = [m.address for m in signals]
        got = rows(s, "select connection_id, address, ts, value_num, value_text, received_at from ("
                      "select connection_id, address, ts, value_num, value_text, received_at from connection_signal_all "
                      "where connection_id = any(:ids) and address = any(:addrs) and ts >= :a and ts < :b "
                      "order by ts desc limit :n) x order by ts, address", ids=ids, addrs=addrs, a=start, b=end,
                   n=MAX_SAMPLES + 1)
        truncated = len(got) > MAX_SAMPLES
        for r in got[-MAX_SAMPLES:]:
            samples.append(RawSample(r.connection_id, r.address, r.ts,
                                     r.value_num if r.value_num is not None else r.value_text, r.received_at))
    drifts = [float(h["clock_drift_seconds"]) for c in conns if (h := _json(c.health, {}))
              and h.get("clock_drift_seconds") is not None]
    drift = max(drifts, key=abs) if drifts else None
    fixes = {r.connection_id: float(r.seconds) for r in rows(
        s, "select connection_id, seconds from clock_correction where connection_id = any(:ids) and undone_at is null "
           "and until_ts is null", ids=ids)} if ids else {}
    clocks = []
    for c in conns:
        state = _json(c.health, {}).get("clock") or {}
        clocks.append(ClockFact(c.endpoint_label, tuple(m.address for m in signals if m.connection_id == c.id),
                                state.get("verdict") or "cannot_tell", state.get("offset_s"), state.get("hint"),
                                fixes.get(c.id)))
    stops = rows(s, "select id, machine_id, started_at, ended_at, reason_code from downtime_counted "
                    "where line_id = :l and started_at < :b and ended_at >= :a order by started_at limit :n",
                 l=line_id, a=start, b=end, n=MAX_STOPS)
    return LineInputs(
        line_id=ln.id, line_name=ln.name, plant_id=ln.plant_id, connection_ids=tuple(ids), signals=tuple(signals),
        samples=tuple(samples), drift_seconds=drift, truncated=truncated,
        stops=tuple(StopRow(r.id, r.machine_id, r.started_at, r.ended_at, r.reason_code) for r in stops if r.machine_id),
        connection_labels={str(c.id): c.endpoint_label for c in conns},
        link_gaps=tuple(line_gaps(s, line_id, start, end)) if ids else (), clocks=tuple(clocks),
        kept_from=kept_from(s, ids))


# ---- the worker ---------------------------------------------------------------------------------------

def monitored_lines(ss: ServiceSession, limit: int = 5000) -> list[tuple[UUID, UUID, UUID]]:
    """(tenant, line, a tenant admin to act as) for every line with a live connection that is on. The worker has no
    signed-in user: the admin is only the identity row-level security needs; the notice is attributed to nobody."""
    return [(r.tenant_id, r.line_id, r.admin_id) for r in rows(
        ss, "select x.tenant_id, x.line_id, (select m.user_id from tenant_member m where m.tenant_id = x.tenant_id "
            "and m.role in ('owner', 'admin') order by (m.role = 'owner') desc, m.user_id limit 1) as admin_id "
            "from (select distinct c.tenant_id, c.line_id from connection c where c.status = 'on') x "
            "where exists (select 1 from tenant_member m where m.tenant_id = x.tenant_id "
            "and m.role in ('owner', 'admin')) order by x.tenant_id, x.line_id limit :n",
        n=max(1, min(int(limit), 5000)))]


def controls_team(s: TenantSession, plant_id: UUID) -> tuple[Optional[UUID], tuple[UUID, ...]]:
    """The plant's Controls team (200) and its members. (None, ()) when the plant has no such team."""
    t = one_or_none(s, "select id from team where plant_id = :p and lower(name) = :n", p=plant_id, n=TEAM_NAME)
    if t is None:
        return None, ()
    members = rows(s, "select user_id from team_member where team_id = :t order by user_id", t=t.id)
    return t.id, tuple(m.user_id for m in members)


def frozen_dedupe_key(connection_id: UUID, finding_key: str) -> str:
    """One notification per frozen episode: the key carries the address and when it began, never the time of the check."""
    digest = hashlib.sha1(finding_key.encode("utf-8")).hexdigest()[:16]
    return f"dq:frozen:{connection_id}:{digest}:{finding_key.rsplit(':', 1)[-1]}"[:200]


def notify_frozen(s: TenantSession, *, line_id: UUID, line_name: str, plant_id: UUID, connection_id: UUID,
                  finding_key: str, machine_name: Optional[str], role_label: str, since: datetime) -> bool:
    """Raise the in-app notification for a frozen signal to the Controls team. True when it was new, False when this
    episode already notified (or there is nobody on the team to tell)."""
    team_id, members = controls_team(s, plant_id)
    if not members:
        return False
    where = machine_name or line_name
    title = (f"Frozen during production: {where} {role_label} since {since.strftime('%H:%M')} UTC "
             f"({line_name}). KPIs for it are marked check this.")
    made = emit(s, EventIn(event_type="data_quality", title=title, dedupe_key=frozen_dedupe_key(connection_id, finding_key),
                           link=f"/lines/{line_id}/data-health", ref_kind="other", audience=members, team_id=team_id))
    return made is not None


__all__ = ["LineInputs", "MAX_SAMPLES", "MappedSignal", "RawSample", "StopRow", "controls_team", "frozen_dedupe_key",
           "line_inputs", "monitored_lines", "notify_frozen"]
