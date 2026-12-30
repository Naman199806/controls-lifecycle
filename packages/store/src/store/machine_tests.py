"""Test on one machine (brief 374): the run, the taps a person made at the machine, and the reads the verdicts need.

The run and its taps are Racklore's own rows; the taps are appended and never touch a measured value. ``rules.machine_test``
judges; nothing is computed here. Read-only toward plant systems.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

MAX_RUNS = 20               # newest runs of one connection listed
MAX_TAPS = 1_000            # a person cannot make more in eight hours; a stuck button is refused
MAX_READINGS = 200_000      # arrival times read for one run

_RUN = ("select id, connection_id, machine_id, person_name, started_at, ends_at, stopped_at, limits, source, "
        "result, kept_at "
        "from machine_test")


@dataclass(frozen=True)
class Run:
    id: UUID
    connection_id: UUID
    machine_id: UUID
    person_name: str
    started_at: datetime
    ends_at: datetime
    stopped_at: Optional[datetime]
    limits: dict[str, Any]
    source: str
    result: Optional[dict[str, Any]] = None     # the report as it was kept, never worked out again
    kept_at: Optional[datetime] = None

    def over_at(self) -> datetime:
        return min(self.ends_at, self.stopped_at) if self.stopped_at else self.ends_at


@dataclass(frozen=True)
class TapRow:
    id: UUID
    kind: str
    at: datetime
    value: Optional[int]


def _run(r: Any) -> Run:
    limits = r.limits if isinstance(r.limits, dict) else json.loads(r.limits)
    return Run(r.id, r.connection_id, r.machine_id, r.person_name, r.started_at, r.ends_at, r.stopped_at, limits,
               r.source, json.loads(r.result) if isinstance(r.result, str) else r.result, r.kept_at)


def get(s: TenantSession, test_id: UUID) -> Run:
    r = one_or_none(s, f"{_RUN} where id = :id", id=test_id)
    if r is None:
        raise StoreNotFound(f"machine_test {test_id} not found", details={"table": "machine_test", "id": str(test_id)})
    return _run(r)


def for_connection(s: TenantSession, connection_id: UUID) -> list[Run]:
    require_visible(s, "connection", connection_id)
    return [_run(r) for r in rows(s, f"{_RUN} where connection_id = :c order by id desc limit :n",
                                  c=connection_id, n=MAX_RUNS)]


def unkept(s: TenantSession, connection_id: UUID, line: datetime) -> list[Run]:
    """Runs with no kept result that reach (an hour either side) behind `line`: their values are about to go."""
    return [_run(r) for r in rows(
        s, f"{_RUN} where connection_id = :c and result is null and started_at - interval '1 hour' < :l "
           "order by started_at limit :n", c=connection_id, l=line, n=MAX_READINGS)]


def about_machine(s: TenantSession, machine_id: UUID, line_id: UUID) -> tuple[Optional[str], bool]:
    """(the machine's name, whether its line is sample data), for a report built outside a request."""
    r = one_or_none(s, "select (select name from machine where id = :m) as name, "
                       "(select sample from line_setup where line_id = :l) as sample", m=machine_id, l=line_id)
    return r.name, bool(r.sample)


def start(s: TenantSession, connection_id: UUID, machine_id: UUID, person_name: str, *, started_at: datetime,
          ends_at: datetime, limits: dict[str, Any], source: str) -> Run:
    """One run at a time on a connection. The connection row is locked, so two starts cannot both win."""
    require_visible(s, "machine", machine_id)
    if one_or_none(s, "select 1 from connection where id = :c for update", c=connection_id) is None:
        raise StoreNotFound(f"connection {connection_id} not found",
                            details={"table": "connection", "id": str(connection_id)})
    if any(r.over_at() > started_at for r in for_connection(s, connection_id)):
        raise StoreInvalidInput("a test is already running on this connection; stop it first",
                                details={"field": "connection_id"})
    name = person_name.strip()
    if not name:
        raise StoreInvalidInput("say who is at the machine", details={"field": "person_name"})
    rid = uuid7()
    execute(s, "insert into machine_test (id, tenant_id, connection_id, machine_id, person_name, started_by, "
               "started_at, ends_at, limits, source) values (:id, :t, :c, :m, :p, :u, :a, :b, cast(:l as jsonb), :s)",
            id=rid, t=s.tenant_id, c=connection_id, m=machine_id, p=name[:120], u=s.user_id, a=started_at, b=ends_at,
            l=json.dumps(limits), s=source)
    return get(s, rid)


def stop(s: TenantSession, test_id: UUID, at_: datetime) -> Run:
    get(s, test_id)
    execute(s, "update machine_test set stopped_at = :a where id = :id and stopped_at is null and ends_at > :a",
            id=test_id, a=at_)
    return get(s, test_id)


def keep_result(s: TenantSession, test_id: UUID, result: dict[str, Any], at_: datetime) -> Run:
    """The finished run's report, written once. The first one stands."""
    execute(s, "update machine_test set result = cast(:r as jsonb), kept_at = :a where id = :id and result is null",
            id=test_id, r=json.dumps(result), a=at_)
    return get(s, test_id)


def taps(s: TenantSession, test_id: UUID) -> list[TapRow]:
    return [TapRow(r.id, r.kind, r.at, None if r.value is None else int(r.value)) for r in
            rows(s, "select id, kind, at, value from machine_test_tap where test_id = :t order by at, id limit :n",
                 t=test_id, n=MAX_TAPS)]


def add_tap(s: TenantSession, test_id: UUID, tap_id: UUID, kind: str, at_: datetime, value: Optional[int]) -> None:
    """Appended. The same tap id sent again (a phone on a poor signal) changes nothing."""
    get(s, test_id)
    if len(taps(s, test_id)) >= MAX_TAPS:
        raise StoreInvalidInput("too many taps in this test", details={"field": "kind"})
    execute(s, "insert into machine_test_tap (id, tenant_id, test_id, kind, at, value, created_by) "
               "values (:id, :t, :r, :k, :a, :v, :u) on conflict (id) do nothing",
            id=tap_id, t=s.tenant_id, r=test_id, k=kind, a=at_, v=value, u=s.user_id)


def arrivals(s: TenantSession, connection_id: UUID, addresses: Sequence[str], start_: datetime,
             end: datetime) -> list[tuple[datetime, datetime]]:
    """(the value's own time, when we received it) for values stamped within an hour of [start, end)."""
    return [(r.ts, r.received_at) for r in rows(
        s, "select ts, received_at from connection_signal_all where connection_id = :c and address = any(:a) "
           "and ts >= cast(:s as timestamptz) - interval '1 hour' "
           "and ts < cast(:e as timestamptz) + interval '1 hour' order by ts limit :n",
        c=connection_id, a=list(addresses), s=start_, e=end, n=MAX_READINGS)]


def reading_stretches(s: TenantSession, connection_id: UUID, start_: datetime,
                      end: datetime) -> Optional[list[tuple[datetime, datetime]]]:
    """When the collector was reading this source. None: it has never said (an older collector)."""
    got = [(r.started_at, r.until_at) for r in rows(
        s, "select started_at, until_at from connection_reading where connection_id = :c and until_at > :s "
           "and started_at < :e order by started_at limit :n", c=connection_id, s=start_, e=end, n=MAX_READINGS)]
    if got or one_or_none(s, "select 1 from connection_reading where connection_id = :c limit 1", c=connection_id):
        return got
    return None


__all__ = ["MAX_RUNS", "MAX_TAPS", "Run", "TapRow", "about_machine", "unkept", "add_tap", "arrivals", "for_connection", "get",
           "keep_result", "reading_stretches", "start", "stop", "taps"]
