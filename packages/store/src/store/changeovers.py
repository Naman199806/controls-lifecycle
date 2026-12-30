"""Changeovers (brief 216): the line's settings, step templates, the runs people record, and the signals and stops the
detection rules (``rules.changeovers``) read. RLS decides what is visible. Read-only toward plant systems."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from . import connections, loss_tree, loss_tree_rules, source_clock
from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

MAX_SIGNALS = 200_000
MAX_STOPS = 5000
MAX_RUNS = 1000
CHANGEOVER_WORDS = re.compile(r"change[\s-]?over", re.IGNORECASE)


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def line_ref(s: TenantSession, line_id: UUID) -> dict[str, Any]:
    r = one_or_none(s, "select l.id, l.name, l.plant_id, c.tz, c.shifts from line l "
                       "left join line_shift_calendar c on c.line_id = l.id where l.id = :l", l=line_id)
    if r is None:
        raise StoreNotFound(f"line {line_id} not found", details={"table": "line"})
    return {"id": str(r.id), "name": r.name, "plant_id": r.plant_id, "tz": r.tz or "UTC", "shifts": _json(r.shifts) or []}


# ---- settings and templates ------------------------------------------------------------------------------------------

_SETTING = ("connection_id", "product_address", "count_address", "ideal_rate_per_min", "target_pct", "sustain_minutes",
            "ideal_by_product")


def get_setting(s: TenantSession, line_id: UUID) -> Optional[dict[str, Any]]:
    r = one_or_none(s, f"select {', '.join(_SETTING)} from changeover_setting where line_id = :l", l=line_id)
    if r is None:
        return None
    out = {k: getattr(r, k) for k in _SETTING}
    out["connection_id"] = str(r.connection_id) if r.connection_id else None
    out["ideal_by_product"] = _json(r.ideal_by_product) or {}
    return out


def save_setting(s: TenantSession, line_id: UUID, user_id: Optional[UUID], values: Mapping[str, Any]) -> None:
    require_visible(s, "line", line_id)
    cid = values.get("connection_id")
    if cid is not None and one_or_none(s, "select 1 as x from connection where id = :c and line_id = :l", c=cid, l=line_id) is None:
        raise StoreInvalidInput("That connection is not one of this line's", details={"field": "connection_id"})
    p = {k: values.get(k) for k in _SETTING}
    p["ideal_by_product"] = json.dumps(p["ideal_by_product"] or {})
    execute(s, f"insert into changeover_setting (tenant_id, line_id, updated_by, {', '.join(_SETTING)}) values (:t, :l, :u, "
               ":connection_id, :product_address, :count_address, :ideal_rate_per_min, :target_pct, :sustain_minutes, "
               "cast(:ideal_by_product as jsonb)) on conflict (tenant_id, line_id) do update set updated_by = excluded.updated_by, "
               f"updated_at = now(), {', '.join(f'{k} = excluded.{k}' for k in _SETTING)}",
            t=s.tenant_id, l=line_id, u=user_id, **p)


def templates(s: TenantSession, line_id: UUID) -> list[dict[str, Any]]:
    return [{"from_product": r.from_product, "to_product": r.to_product, "planned_minutes": r.planned_minutes,
             "steps": _json(r.steps)} for r in rows(
        s, "select from_product, to_product, planned_minutes, steps from changeover_template where line_id = :l "
           "order by from_product, to_product limit 500", l=line_id)]


def save_template(s: TenantSession, line_id: UUID, from_product: str, to_product: str, planned: Optional[float],
                  steps: Sequence[Mapping[str, Any]]) -> None:
    require_visible(s, "line", line_id)
    execute(s, "insert into changeover_template (id, tenant_id, line_id, from_product, to_product, planned_minutes, steps) "
               "values (:id, :t, :l, :a, :b, :p, cast(:s as jsonb)) on conflict (tenant_id, line_id, from_product, to_product) "
               "do update set planned_minutes = excluded.planned_minutes, steps = excluded.steps, updated_at = now()",
            id=uuid7(), t=s.tenant_id, l=line_id, a=from_product, b=to_product, p=planned, s=json.dumps(list(steps)))


# ---- what detection reads --------------------------------------------------------------------------------------------

def signals(s: TenantSession, connection_id: UUID, address: str, start: datetime, end: datetime, *,
            every: bool = False) -> list[tuple[datetime, Any]]:
    """One tag's values in [start, end), oldest first. ``every``: all of them in pages (what is stored is made from a
    bounded stretch and may leave none out); else the newest ``MAX_SIGNALS``."""
    if every:
        return [(r.ts, r.value) for r in connections.signals_between(s, connection_id, start, end, addresses=[address])]
    got = rows(s, "select ts, value_num, value_text from connection_signal where connection_id = :c and address = :a "
                  "and ts >= :s and ts < :e order by ts desc limit :n",
               c=connection_id, a=address, s=start, e=end, n=MAX_SIGNALS)
    return [(r.ts, r.value_num if r.value_num is not None else r.value_text) for r in reversed(got)]


def value_before(s: TenantSession, connection_id: UUID, address: str, at: datetime) -> Optional[tuple[datetime, Any]]:
    got = connections.last_before(s, connection_id, at, [address])
    return (got[0].ts, got[0].value) if got else None


def clock(s: Any, connection_id: UUID) -> tuple[Any, Optional[datetime]]:
    """(the clock correction in force, the time before which the connection's raw values were removed)."""
    return source_clock.active(s, connection_id), connections.kept_from(s, [connection_id])


def changeover_stops(s: TenantSession, line_id: UUID, plant_id: UUID, start: datetime, end: datetime) -> list[dict[str, Any]]:
    """Stops with a changeover reason: the reason a person gave (brief 211), else the recorded text or fault code, rolled
    up through the plant's loss tree (brief 213) to "setup and changeover". Without a tree, the word "changeover"."""
    tree = loss_tree.read_tree(s, plant_id)
    nodes, entries = tree["nodes"], loss_tree.read_fault_map(s, plant_id)
    got = rows(s, "select d.id, d.machine_id, d.started_at, d.ended_at, d.is_open, d.reason_code, d.reason_text, "
                  "r.reason_id, r.reason_label from downtime_counted d left join lateral (select reason_id, reason_label "
                  "from stop_reason where stop_id = d.id order by segment, created_at desc limit 1) r on true "
                  "where d.line_id = :l and d.started_at < :e and (d.ended_at >= :s or d.is_open) "
                  "order by d.started_at desc limit :n", l=line_id, s=start, e=end, n=MAX_STOPS)
    out = []
    for r in reversed(got):
        if r.reason_id:          # what a person said wins over what the machine reported
            stop = loss_tree_rules.Stop(0, reason=r.reason_id)
            text = f"{r.reason_id} {r.reason_label}"
        else:
            stop = loss_tree_rules.Stop(0, reason=r.reason_text, fault=r.reason_code,
                                        machine_id=str(r.machine_id) if r.machine_id else None)
            text = r.reason_text or ""
        if r.reason_id == "changeover" or loss_tree_rules.classify(stop, nodes, entries) == "setup_changeover" or (not tree["exists"] and CHANGEOVER_WORDS.search(text)):
            out.append({"id": str(r.id), "start": r.started_at, "end": None if r.is_open else r.ended_at})
    return out


# ---- what was found in the values (brief 380) ------------------------------------------------------------------------

#: the line before which this row's connection has had its raw values removed, in the time the numbers are shown in
_REMOVED = ("(select c.raw_removed_before + make_interval(secs => coalesce((select k.seconds from clock_correction k "
            "where k.connection_id = c.id and k.undone_at is null and k.until_ts is null limit 1), 0)) "
            "from connection c where c.id = f.connection_id)")
#: a row whose values are all still held (not removed, its connection still there): it can be worked out again
_HELD = f"(exists (select 1 from connection c where c.id = f.connection_id) and f.started_at >= coalesce({_REMOVED}, f.started_at))"

_FOUND = ("started_at", "ended_at", "settled_at", "connection_id", "from_product", "to_product", "status", "trigger_kind",
          "stop_ids", "rule", "came_from")


def found_targets(s: Any) -> list[tuple[UUID, UUID]]:
    """(tenant, line) for every line whose changeovers are found in a connection's values (all companies; the job)."""
    return [(r.tenant_id, r.line_id) for r in rows(
        s, "select tenant_id, line_id from changeover_setting where connection_id is not null order by tenant_id, line_id")]


def lines_of(s: Any, connection_id: UUID) -> list[UUID]:
    return [r.line_id for r in rows(s, "select line_id from changeover_setting where connection_id = :c", c=connection_id)]


def found_state(s: Any, line_id: UUID) -> tuple[Optional[datetime], list[list[Any]]]:
    """(complete up to, the changeover stops the stored rows were made from)."""
    r = one_or_none(s, "select upto, stops from changeover_found_state where line_id = :l", l=line_id)
    return (None, []) if r is None else (r.upto, _json(r.stops))


def lock_state(s: Any, tenant_id: UUID, line_id: UUID) -> tuple[Optional[datetime], list[list[Any]]]:
    """The same, held until the caller commits: two jobs, or a job and a late upload, never cross."""
    execute(s, "insert into changeover_found_state (tenant_id, line_id) values (:t, :l) on conflict (line_id) do nothing",
            t=tenant_id, l=line_id)
    r = one_or_none(s, "select upto, stops from changeover_found_state where line_id = :l for update", l=line_id)
    return r.upto, _json(r.stops)


def redo(s: Any, line_id: UUID, since: Optional[datetime]) -> None:
    """What the stored rows are made from changed at `since` (None: the settings): from there on they are read from the
    values again until the job has stored them again. Rows whose values were removed are never touched."""
    if since is None:
        execute(s, "update changeover_found_state set upto = null, stops = '[]'::jsonb where line_id = :l", l=line_id)
    elif since < datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0):
        # nothing of the running hour is stored yet, so live uploads never wait here. A step the job is in the middle of
        # holds the row: this waits for it and then applies.
        execute(s, "update changeover_found_state set upto = case when upto > :s then :s else upto end where line_id = :l",
                l=line_id, s=since)


def stored(s: Any, line_id: UUID, start: datetime, upto: Optional[datetime]) -> list[dict[str, Any]]:
    """Stored changeovers from `start`, oldest first: those complete up to `upto`, and every one whose values are gone."""
    got = rows(s, f"select {', '.join(_FOUND)}, {_HELD} as held from changeover_found f where f.line_id = :l "
                  f"and f.started_at >= :a and (f.settled_at < coalesce(cast(:u as timestamptz), '-infinity') "
                  f"or not {_HELD}) order by f.started_at desc limit :n", l=line_id, a=start, u=upto, n=MAX_STOPS)
    return [{**{k: getattr(r, k) for k in _FOUND}, "held": r.held, "stop_ids": _json(r.stop_ids),
             "came_from": _json(r.came_from)} for r in reversed(got)]


def replace_found(s: Any, tenant_id: UUID, line_id: UUID, connection_id: UUID, since: datetime, upto: datetime,
                  items: Sequence[Mapping[str, Any]], stops: Sequence[Sequence[Any]]) -> None:
    """Put `items` in place of the rows settled from `since` to `upto` and record that they are complete up to `upto`.
    A row whose values were removed stays, and nothing is written over the stretch it covers."""
    execute(s, f"delete from changeover_found f where f.line_id = :l and f.settled_at >= :a and f.settled_at < :u and {_HELD}",
            l=line_id, a=since, u=upto)
    for it in items:
        execute(s, f"insert into changeover_found (tenant_id, line_id, {', '.join(_FOUND)}) "
                   "select :t, :l, cast(:started_at as timestamptz), cast(:ended_at as timestamptz), "
                   "cast(:settled_at as timestamptz), :connection_id, :from_product, :to_product, :status, :trigger_kind, "
                   "cast(:stop_ids as jsonb), :rule, cast(:came_from as jsonb) "
                   f"where not exists (select 1 from changeover_found f where f.line_id = :l and not {_HELD} "
                   "and f.started_at <= :settled_at and coalesce(f.ended_at, f.started_at) >= :started_at) "
                   "on conflict (line_id, started_at) do nothing",
                t=tenant_id, l=line_id, **{**it, "connection_id": connection_id, "stop_ids": json.dumps(it["stop_ids"]),
                                           "came_from": json.dumps(it["came_from"])})
    execute(s, "update changeover_found_state set upto = :u, stops = cast(:s as jsonb) where line_id = :l",
            l=line_id, u=upto, s=json.dumps([list(x) for x in stops]))


def keep_upto(s: Any, line_id: UUID, upto: datetime) -> None:
    execute(s, "update changeover_found_state set upto = :u where line_id = :l", l=line_id, u=upto)


def oldest_value(s: Any, connection_id: UUID, addresses: Sequence[str]) -> Optional[datetime]:
    got = [one_or_none(s, "select min(ts) as a from connection_signal where connection_id = :c and address = :a",
                       c=connection_id, a=x).a for x in addresses]
    return min((t for t in got if t is not None), default=None)


# ---- runs and taps ---------------------------------------------------------------------------------------------------

def runs(s: TenantSession, line_id: UUID, since: datetime) -> list[dict[str, Any]]:
    got = rows(s, "select id, from_product, to_product, started_at, finished_at, planned_minutes, steps, crew, notes "
                  "from changeover_run where line_id = :l and started_at >= :a order by started_at desc limit :n",
               l=line_id, a=since, n=MAX_RUNS)
    out = [{"id": str(r.id), "from_product": r.from_product, "to_product": r.to_product, "started_at": r.started_at,
            "finished_at": r.finished_at, "planned_minutes": r.planned_minutes, "steps": _json(r.steps), "crew": r.crew,
            "notes": r.notes, "taps": []} for r in got]
    by_id = {r["id"]: r for r in out}
    if by_id:
        for t in rows(s, "select run_id, step_id, tapped_at, undo from changeover_tap where run_id = any(:ids) order by tapped_at",
                      ids=[UUID(i) for i in by_id]):
            by_id[str(t.run_id)]["taps"].append({"step_id": t.step_id, "at": t.tapped_at, "undo": t.undo})
    return out


def _run_line(s: TenantSession, run_id: UUID) -> Optional[UUID]:
    r = one_or_none(s, "select line_id from changeover_run where id = :i", i=run_id)
    return r.line_id if r else None


def start_run(s: TenantSession, line_id: UUID, user_id: Optional[UUID], run_id: UUID, *, from_product: str, to_product: str,
              started_at: datetime) -> bool:
    """False when the run is already there (a retry). The steps and planned time are copied from the pair's template."""
    require_visible(s, "line", line_id)
    have = templates(s, line_id)
    pick = next((t for t in have if (t["from_product"], t["to_product"]) == (from_product, to_product)), None) \
        or next((t for t in have if not t["from_product"] and not t["to_product"]), None)
    return bool(rows(s, "insert into changeover_run (id, tenant_id, line_id, from_product, to_product, started_at, "
                        "planned_minutes, steps, created_by) values (:id, :t, :l, :a, :b, :s, :p, cast(:st as jsonb), :u) "
                        "on conflict (id) do nothing returning id", id=run_id, t=s.tenant_id, l=line_id, a=from_product,
                     b=to_product, s=started_at, p=pick["planned_minutes"] if pick else None,
                     st=json.dumps(pick["steps"] if pick else []), u=user_id))


def add_tap(s: TenantSession, run_id: UUID, user_id: Optional[UUID], *, client_id: str, step_id: str, at: datetime,
            undo: bool) -> bool:
    if _run_line(s, run_id) is None:
        raise StoreNotFound("changeover not found", details={"table": "changeover_run"})
    return bool(rows(s, "insert into changeover_tap (id, tenant_id, run_id, step_id, tapped_at, undo, client_id, created_by) "
                        "values (:id, :t, :r, :s, :a, :x, :c, :u) on conflict (tenant_id, client_id) do nothing returning id",
                     id=uuid7(), t=s.tenant_id, r=run_id, s=step_id, a=at, x=undo, c=client_id, u=user_id))


def update_run(s: TenantSession, run_id: UUID, changes: Mapping[str, Any]) -> None:
    allowed = {k: v for k, v in changes.items() if k in ("finished_at", "crew", "notes", "planned_minutes") and v is not None}
    if not allowed:
        return
    n = execute(s, f"update changeover_run set {', '.join(f'{k} = :{k}' for k in allowed)}, updated_at = now() where id = :id",
                id=run_id, **allowed)
    if not n:
        raise StoreNotFound("changeover not found", details={"table": "changeover_run"})


# ---- SMED projects ---------------------------------------------------------------------------------------------------

def link_project(s: TenantSession, line_id: UUID, project_id: UUID, from_product: str, to_product: str) -> None:
    if one_or_none(s, "select 1 as x from project where id = :p and line_id = :l", p=project_id, l=line_id) is None:
        raise StoreNotFound("project not found on this line", details={"table": "project"})
    execute(s, "insert into changeover_project (tenant_id, project_id, line_id, from_product, to_product) "
               "values (:t, :p, :l, :a, :b) on conflict (tenant_id, project_id) do update set from_product = excluded.from_product, "
               "to_product = excluded.to_product", t=s.tenant_id, p=project_id, l=line_id, a=from_product, b=to_product)


def smed_projects(s: TenantSession, line_id: UUID) -> list[dict[str, Any]]:
    return [{"id": str(r.id), "title": r.title, "status": r.status, "completed_on": r.completed_on,
             "from_product": r.from_product, "to_product": r.to_product} for r in rows(
        s, "select p.id, p.title, p.status, p.completed_on, c.from_product, c.to_product from changeover_project c "
           "join project p on p.id = c.project_id where c.line_id = :l order by c.created_at desc limit 100", l=line_id)]


def connection_options(s: TenantSession, line_id: UUID) -> list[dict[str, Any]]:
    """The line's connections with the tag names a person can pick from (mapped and browsed addresses)."""
    out = []
    for r in rows(s, "select id, endpoint_label, browse from connection where line_id = :l order by created_at limit 20", l=line_id):
        mapped = [m.address for m in rows(s, "select address from signal_map where connection_id = :c limit 500", c=r.id)]
        browsed = [b.get("address") for b in (_json(r.browse) or [])[:500] if b.get("address")]
        out.append({"id": str(r.id), "label": r.endpoint_label, "addresses": sorted(set(mapped) | set(browsed))})
    return out
