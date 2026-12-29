"""SQL behind the /v1 reads. Every query runs in the caller's tenant session, so row-level security decides what is visible."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import text

from .common import DEFAULT_LIMIT, decode_cursor, encode_cursor


def _rows(s: Any, sql: str, params: dict[str, Any]) -> list[Any]:
    return list(s.conn.execute(text(sql), params))


def keyset(s: Any, kind: str, select: str, where: list[str], params: dict[str, Any], *, key: str, key_type: str,
           key_attr: str, cursor: str | None, limit: int, mapper: Callable[[Any], Any], ident: str = "id",
           desc: bool = False) -> tuple[list[Any], str | None]:
    """One page ordered by (key, id). ``key`` is the SQL expression, ``key_attr`` the row attribute holding it."""
    where, params = list(where), dict(params)
    after = decode_cursor(kind, cursor)
    if after is not None:
        op = "<" if desc else ">"
        where.append(f"({key}, {ident}) {op} (cast(:_ck as {key_type}), cast(:_ci as uuid))")
        params["_ck"], params["_ci"] = after
    order = "desc" if desc else "asc"
    sql = select + (" where " + " and ".join(where) if where else "") + f" order by {key} {order}, {ident} {order} limit :_lim"
    params["_lim"] = (limit or DEFAULT_LIMIT) + 1
    got = _rows(s, sql, params)
    page = got[:limit]
    nxt = encode_cursor(kind, getattr(page[-1], key_attr), page[-1].id) if len(got) > limit and page else None
    return [mapper(r) for r in page], nxt


def _window(where: list[str], params: dict[str, Any], col: str, start: datetime | None, end: datetime | None) -> None:
    if start is not None:
        where.append(f"{col} >= :_from")
        params["_from"] = start
    if end is not None:
        where.append(f"{col} < :_to")
        params["_to"] = end


def plants(s, cursor, limit):
    return keyset(s, "plants", "select id, name from plant", [], {}, key="id", key_type="uuid", key_attr="id",
                  cursor=cursor, limit=limit, mapper=lambda r: dict(id=r.id, name=r.name))


def lines(s, plant_id: UUID | None, cursor, limit):
    where, params = [], {}
    if plant_id:
        where.append("plant_id = :p")
        params["p"] = plant_id
    return keyset(s, "lines", "select id, plant_id, name from line", where, params, key="id", key_type="uuid",
                  key_attr="id", cursor=cursor, limit=limit, mapper=lambda r: dict(id=r.id, plant_id=r.plant_id, name=r.name))


ASSET_SELECT = ("select id, line_id, name, external_id, source_format, oem, model, serial_number, category, criticality, "
                "location, parent_machine_id from machine")


def asset_dict(r) -> dict[str, Any]:
    return dict(id=r.id, line_id=r.line_id, name=r.name, external_id=r.external_id, external_system=r.source_format,
                manufacturer=r.oem, model=r.model, serial_number=r.serial_number, category=r.category or "other",
                criticality=r.criticality, location=r.location, parent_id=r.parent_machine_id)


def assets(s, line_id, external_id, external_system, cursor, limit):
    where, params = [], {}
    if line_id:
        where.append("line_id = :l")
        params["l"] = line_id
    if external_id:
        where.append("external_id = :x")
        params["x"] = external_id
    if external_system:
        where.append("source_format = :xs")
        params["xs"] = external_system
    return keyset(s, "assets", ASSET_SELECT, where, params, key="id", key_type="uuid", key_attr="id",
                  cursor=cursor, limit=limit, mapper=asset_dict)


def stops(s, line_id, machine_id, planned, start, end, cursor, limit):
    where, params = [], {}
    for col, val, name in (("line_id", line_id, "l"), ("machine_id", machine_id, "m")):
        if val:
            where.append(f"{col} = :{name}")
            params[name] = val
    if planned is not None:
        where.append("planned = :pl")
        params["pl"] = planned
    _window(where, params, "started_at", start, end)
    sel = ("select id, line_id, machine_id, started_at, ended_at, planned, reason_code, reason_text, "
           "extract(epoch from ended_at - started_at)::int as duration_seconds from downtime_counted")
    return keyset(s, "stops", sel, where, params, key="started_at", key_type="timestamptz", key_attr="started_at",
                  cursor=cursor, limit=limit, mapper=lambda r: dict(
                      id=r.id, line_id=r.line_id, machine_id=r.machine_id, started_at=r.started_at, ended_at=r.ended_at,
                      duration_seconds=r.duration_seconds, planned=r.planned, reason_code=r.reason_code,
                      reason_text=r.reason_text, source="stop_log"))


def counted_stops(s, line_id, machine_id, start, end, cursor, limit):
    """The stops behind the line's downtime number (``rules.downtime``), from the record it picks, so that
    ``counted_seconds`` added up over every page is that number."""
    from rules.downtime import minutes_in

    from ... import downtime as downtime_api

    d = downtime_api.of_line(s, line_id, start, end)
    got = sorted((x for x in d.records if machine_id is None or x.machine_id == str(machine_id)),
                 key=lambda x: (x.started_at, x.id))
    after = decode_cursor("stops_counted", cursor)
    if after is not None:
        at, ident = datetime.fromisoformat(after[0]), after[1]
        got = [x for x in got if (x.started_at, x.id) > (at, ident)]
    size = limit or DEFAULT_LIMIT
    page = got[:size]
    nxt = encode_cursor("stops_counted", page[-1].started_at, page[-1].id) if len(got) > size else None
    return [dict(id=x.id, line_id=line_id, machine_id=x.machine_id, started_at=x.started_at, ended_at=x.ended_at,
                 duration_seconds=int((x.ended_at - x.started_at).total_seconds()), planned=False,
                 reason_code=x.reason_code, reason_text=x.reason_text, source=x.source,
                 counted_seconds=round(minutes_in(x, start, end) * 60, 1)) for x in page], nxt


def _num(v):
    return None if v is None else float(v)


def oee_shift(s, line_id, start, end, cursor, limit):
    where, params = ["sections->'numbers' is not null"], {}
    if line_id:
        where.append("line_id = :l")
        params["l"] = line_id
    _window(where, params, "start_at", start, end)
    sel = ("select id, line_id, shift_name, shift_day, start_at, end_at, sections->'numbers'->>'oee' as oee, "
           "sections->'numbers'->>'availability' as availability, sections->'numbers'->>'performance' as performance, "
           "sections->'numbers'->>'quality' as quality from shift_report")
    return keyset(s, "oee_shift", sel, where, params, key="start_at", key_type="timestamptz", key_attr="start_at",
                  cursor=cursor, limit=limit, mapper=lambda r: dict(
                      grain="shift", line_id=r.line_id, period_start=r.start_at, period_end=r.end_at,
                      shift_name=r.shift_name, shift_day=r.shift_day, oee=_num(r.oee), availability=_num(r.availability),
                      performance=_num(r.performance), quality=_num(r.quality)))


def oee_day(s, line_id, start, end, cursor, limit):
    where, params = ["kpi_key = 'oee'", "owner_kind = 'line'", "grain = 'day'"], {}
    if line_id:
        where.append("owner_id = :l")
        params["l"] = line_id
    _window(where, params, "period_start", start, end)
    # kpi_value has no surrogate id: its key is (owner, period). The owner id stands in for `id` in the cursor.
    sel = ("select owner_id as id, owner_id, period_start, (period_start::timestamp at time zone 'UTC') as period_ts, "
           "value, status from kpi_value")
    return keyset(s, "oee_day", sel, where, params, key="period_start", key_type="date", key_attr="period_start", ident="owner_id",
                  cursor=cursor, limit=limit, mapper=lambda r: dict(
                      grain="day", line_id=r.owner_id, period_start=r.period_ts, oee=_num(r.value), status=r.status))


def work_orders(s, machine_id, status, start, end, cursor, limit):
    where, params = [], {}
    if machine_id:
        where.append("machine_id = :m")
        params["m"] = machine_id
    if status == "open":
        where.append("closed_at is null")
    elif status == "closed":
        where.append("closed_at is not null")
    _window(where, params, "coalesce(opened_at, created_at)", start, end)
    sel = ("select id, machine_id, external_id, wo_type, description, opened_at, closed_at, downtime_minutes, "
           "coalesce(opened_at, created_at) as sort_at from work_order")
    return keyset(s, "work_orders", sel, where, params, key="coalesce(opened_at, created_at)", key_type="timestamptz",
                  key_attr="sort_at", cursor=cursor, limit=limit, mapper=lambda r: dict(
                      id=r.id, machine_id=r.machine_id, external_id=r.external_id, type=r.wo_type,
                      status="closed" if r.closed_at else "open", description=r.description, opened_at=r.opened_at,
                      closed_at=r.closed_at, downtime_minutes=r.downtime_minutes))


def alarms(s, machine_id, kind, start, end, cursor, limit):
    where, params = [], {}
    if machine_id:
        where.append("machine_id = :m")
        params["m"] = machine_id
    if kind:
        where.append("kind = :k")
        params["k"] = kind
    _window(where, params, "ts", start, end)
    sel = "select id, machine_id, kind, ts, alarm_key, alarm_text, severity, source from alarm_event"
    return keyset(s, "alarms", sel, where, params, key="ts", key_type="timestamptz", key_attr="ts", cursor=cursor,
                  limit=limit, mapper=lambda r: dict(id=r.id, machine_id=r.machine_id, kind=r.kind, at=r.ts,
                                                      alarm_key=r.alarm_key, text=r.alarm_text, severity=r.severity,
                                                      source=r.source))


def handovers(s, line_id, status, start, end, cursor, limit):
    where, params = [], {}
    if line_id:
        where.append("line_id = :l")
        params["l"] = line_id
    if status:
        where.append("status = :st")
        params["st"] = status
    _window(where, params, "start_at", start, end)
    sel = ("select id, line_id, shift_name, shift_day, start_at, end_at, status, signed_name, signed_at, "
           "acknowledged_at, lead_notes from shift_report")
    return keyset(s, "handovers", sel, where, params, key="start_at", key_type="timestamptz", key_attr="start_at",
                  cursor=cursor, limit=limit, mapper=lambda r: dict(
                      id=r.id, line_id=r.line_id, shift_name=r.shift_name, shift_day=r.shift_day, start_at=r.start_at,
                      end_at=r.end_at, status=r.status, signed_by_name=r.signed_name, signed_at=r.signed_at,
                      acknowledged_at=r.acknowledged_at, lead_notes=r.lead_notes))


def kpis(s, kpi_key, owner_kind, owner_id, grain, start, end, cursor, limit):
    where, params = [], {}
    for col, val, name in (("kpi_key", kpi_key, "k"), ("owner_kind", owner_kind, "ok"), ("owner_id", owner_id, "oi"),
                           ("grain", grain, "g")):
        if val:
            where.append(f"{col} = :{name}")
            params[name] = val
    if start is not None:
        where.append("period_start >= :_fd")
        params["_fd"] = start.date()
    if end is not None:
        where.append("period_start < :_td")
        params["_td"] = end.date()
    sk = "period_start::text || '|' || kpi_key || '|' || owner_kind || '|' || grain"
    sel = (f"select owner_id as id, kpi_key, owner_kind, owner_id, grain, period_start, value, status, coverage_pct, "
           f"({sk}) as sk from kpi_value")
    return keyset(s, "kpis", sel, where, params, key=f"({sk})", key_type="text", key_attr="sk", ident="owner_id",
                  cursor=cursor, limit=limit, mapper=lambda r: dict(
                      kpi_key=r.kpi_key, owner_kind=r.owner_kind, owner_id=r.owner_id, grain=r.grain,
                      period_start=r.period_start, value=_num(r.value), status=r.status, coverage_pct=float(r.coverage_pct)))
