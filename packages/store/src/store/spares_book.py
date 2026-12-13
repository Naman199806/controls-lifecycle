"""Spares per line (brief 198): parts list (BOM) per machine, stock per plant, reservations for work orders.

Tables from migration 0198. Part identity is the normalised catalog number plus series (exact match; a
different series is a different part). Availability is ``on_hand`` minus open reservations. Reserving never
changes on-hand; closing the order consumes the reservation (on-hand drops once); releasing frees it.
Every change to on-hand or to a reservation appends a ``spare_movement`` row, so history is kept.
Read-only toward plants: nothing here is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional, Sequence
from uuid import UUID

from parser import normalize_catalog_number

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

MAX_ROWS = 5000
SOURCES = ("manual", "csv", "recommendation")


def _bad(field: str, message: str, **d: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field, **d})


def _split(raw: str) -> tuple[str, str, Optional[str]]:
    raw = (raw or "").strip()
    if not raw or len(raw) > 100:
        raise _bad("catalog_number", "catalog number is required (max 100 characters)")
    base, series = normalize_catalog_number(raw)
    if not base:
        raise _bad("catalog_number", "catalog number is required")
    return raw, base, series or None


def _int(name: str, v: Any, *, lo: int = 0, hi: int = 10000, none_ok: bool = False) -> Optional[int]:
    if v is None or v == "":
        if none_ok:
            return None
        raise _bad(name, f"{name} is required")
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise _bad(name, f"{name} must be a whole number") from None
    if not lo <= n <= hi:
        raise _bad(name, f"{name} must be between {lo} and {hi}")
    return n


# ---- BOM -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class MachinePart:
    id: UUID
    machine_id: UUID
    vendor: str
    raw_catalog_number: str
    catalog_number: str
    series: Optional[str]
    description: Optional[str]
    qty_installed: int
    critical: bool
    source: str


_BOM_COLS = ("id, machine_id, vendor, raw_catalog_number, catalog_number, series, description, qty_installed, "
             "critical, source")


def _part(r) -> MachinePart:
    return MachinePart(r.id, r.machine_id, r.vendor, r.raw_catalog_number, r.catalog_number, r.series,
                       r.description, r.qty_installed, r.critical, r.source)


def bom_list(s: TenantSession, machine_id: UUID) -> list[MachinePart]:
    require_visible(s, "machine", machine_id)
    return [_part(r) for r in rows(s, f"select {_BOM_COLS} from machine_part where machine_id = :m "
                                      "order by critical desc, catalog_number, series nulls first, id limit :n",
                                   m=machine_id, n=MAX_ROWS)]


def bom_add(s: TenantSession, machine_id: UUID, catalog_number: str, *, vendor: str = "", description: Optional[str] = None,
            qty_installed: int = 1, critical: bool = False, source: str = "manual") -> MachinePart:
    """Add a part to the machine's list; adding one already there raises its quantity instead (no duplicates)."""
    require_visible(s, "machine", machine_id)
    raw, base, series = _split(catalog_number)
    if source not in SOURCES:
        raise _bad("source", "unknown source", allowed=list(SOURCES))
    qty = _int("qty_installed", qty_installed, lo=1)
    vendor = (vendor or "").strip()[:120]
    desc = (description or "").strip()[:300] or None
    r = one_or_none(
        s, "insert into machine_part (id, tenant_id, machine_id, vendor, raw_catalog_number, catalog_number, series,"
           " description, qty_installed, critical, source) values (:id, :t, :m, :v, :raw, :b, :se, :d, :q, :c, :src)"
           " on conflict (machine_id, catalog_number, coalesce(series, '')) do update set"
           " qty_installed = least(10000, machine_part.qty_installed + excluded.qty_installed),"
           " critical = machine_part.critical or excluded.critical, updated_at = now()"
           f" returning {_BOM_COLS}",
        id=uuid7(), t=s.tenant_id, m=machine_id, v=vendor, raw=raw, b=base, se=series, d=desc, q=qty,
        c=bool(critical), src=source)
    return _part(r)


def bom_update(s: TenantSession, part_id: UUID, *, qty_installed: Optional[int] = None, critical: Optional[bool] = None,
               vendor: Optional[str] = None, description: Optional[str] = None) -> MachinePart:
    sets, p = ["updated_at = now()"], {"id": part_id}
    if qty_installed is not None:
        sets.append("qty_installed = :q"); p["q"] = _int("qty_installed", qty_installed, lo=1)
    if critical is not None:
        sets.append("critical = :c"); p["c"] = bool(critical)
    if vendor is not None:
        sets.append("vendor = :v"); p["v"] = vendor.strip()[:120]
    if description is not None:
        sets.append("description = :d"); p["d"] = description.strip()[:300] or None
    r = one_or_none(s, f"update machine_part set {', '.join(sets)} where id = :id returning {_BOM_COLS}", **p)
    if r is None:
        raise StoreNotFound(f"machine_part {part_id} not found", details={"table": "machine_part", "id": str(part_id)})
    return _part(r)


def bom_remove(s: TenantSession, part_id: UUID) -> None:
    if execute(s, "delete from machine_part where id = :id", id=part_id) == 0:
        raise StoreNotFound(f"machine_part {part_id} not found", details={"table": "machine_part", "id": str(part_id)})


@dataclass(frozen=True)
class WhereUsed:
    machine_id: UUID
    machine_name: str
    line_id: UUID
    line_name: str
    plant_id: UUID
    qty_installed: int
    critical: bool


def where_used(s: TenantSession, catalog_number: str, *, plant_id: Optional[UUID] = None) -> list[WhereUsed]:
    """Every machine and line using the part (exact base + series; no series given matches any series)."""
    _, base, series = _split(catalog_number)
    got = rows(
        s, "select mp.machine_id, m.name as machine_name, l.id as line_id, l.name as line_name, l.plant_id,"
           " mp.qty_installed, mp.critical from machine_part mp join machine m on m.id = mp.machine_id"
           " join line l on l.id = m.line_id where mp.catalog_number = :b"
           " and (cast(:se as text) is null or coalesce(mp.series, '') = :se)"
           " and (cast(:p as uuid) is null or l.plant_id = :p) order by l.name, m.name limit :n",
        b=base, se=series, p=plant_id, n=MAX_ROWS)
    return [WhereUsed(r.machine_id, r.machine_name, r.line_id, r.line_name, r.plant_id, r.qty_installed, r.critical)
            for r in got]


@dataclass(frozen=True)
class LinePartRow:
    machine_id: UUID
    machine_name: str
    criticality: Optional[int]
    vendor: str
    raw_catalog_number: str
    catalog_number: str
    series: Optional[str]
    qty_installed: int
    critical: bool
    lifecycle_status: str
    lifecycle_source_url: Optional[str]


def line_parts(s: TenantSession, line_id: UUID, *, critical_only: bool = True) -> list[LinePartRow]:
    """The line's parts with the confirmed lifecycle status of each (series match first, then base number)."""
    require_visible(s, "line", line_id)
    got = rows(
        s, "select mp.machine_id, m.name as machine_name, m.criticality, mp.vendor, mp.raw_catalog_number,"
           " mp.catalog_number, mp.series, mp.qty_installed, mp.critical from machine_part mp"
           " join machine m on m.id = mp.machine_id where m.line_id = :l and (not :c or mp.critical)"
           " order by m.name, mp.catalog_number limit :n", l=line_id, c=critical_only, n=MAX_ROWS)
    life: dict[tuple[str, Optional[str]], Any] = {}
    bases = sorted({r.catalog_number for r in got})
    if bases:
        for r in rows(s, "select distinct on (p.catalog_number, p.series) p.catalog_number, p.series, lr.status, lr.source_url"
                         " from catalog_part p join lifecycle_record lr on lr.catalog_part_id = p.id"
                         " where p.catalog_number = any(:b) order by p.catalog_number, p.series, lr.checked_on desc, lr.id desc",
                      b=bases):
            life[(r.catalog_number, r.series)] = r
    out = []
    for r in got:
        lc = life.get((r.catalog_number, r.series)) or life.get((r.catalog_number, None))
        out.append(LinePartRow(r.machine_id, r.machine_name, r.criticality, r.vendor, r.raw_catalog_number,
                               r.catalog_number, r.series, r.qty_installed, r.critical,
                               lc.status if lc else "unknown", lc.source_url if lc else None))
    return out


# ---- stock -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Stock:
    id: UUID
    plant_id: UUID
    vendor: str
    raw_catalog_number: str
    catalog_number: str
    series: Optional[str]
    description: Optional[str]
    on_hand: int
    reserved: int
    min_qty: int
    max_qty: Optional[int]
    bin: Optional[str]
    unit_cost: Optional[Decimal]
    lead_time_days: Optional[int]
    updated_at: datetime


_STOCK_SQL = ("select st.id, st.plant_id, st.vendor, st.raw_catalog_number, st.catalog_number, st.series, st.description,"
              " st.on_hand, coalesce((select sum(r.qty) from spare_reservation r where r.stock_id = st.id"
              " and r.status = 'reserved'), 0)::int as reserved, st.min_qty, st.max_qty, st.bin, st.unit_cost,"
              " st.lead_time_days, st.updated_at from spare_stock st")


def _stock(r) -> Stock:
    return Stock(r.id, r.plant_id, r.vendor, r.raw_catalog_number, r.catalog_number, r.series, r.description, r.on_hand,
                 r.reserved, r.min_qty, r.max_qty, r.bin, r.unit_cost, r.lead_time_days, r.updated_at)


def stock_list(s: TenantSession, plant_id: UUID) -> list[Stock]:
    require_visible(s, "plant", plant_id)
    return [_stock(r) for r in rows(s, _STOCK_SQL + " where st.plant_id = :p order by st.catalog_number, st.series nulls first"
                                                      " limit :n", p=plant_id, n=MAX_ROWS)]


def stock_get(s: TenantSession, stock_id: UUID) -> Stock:
    r = one_or_none(s, _STOCK_SQL + " where st.id = :id", id=stock_id)
    if r is None:
        raise StoreNotFound(f"spare_stock {stock_id} not found", details={"table": "spare_stock", "id": str(stock_id)})
    return _stock(r)


def _move(s: TenantSession, st_id: UUID, plant_id: UUID, kind: str, delta: int, after: int, *,
          work_order_ref: Optional[str] = None, note: Optional[str] = None) -> None:
    execute(s, "insert into spare_movement (id, tenant_id, plant_id, stock_id, kind, delta, on_hand_after, work_order_ref,"
               " note, created_by) values (:id, :t, :p, :st, :k, :d, :a, :w, :n, :u)",
            id=uuid7(), t=s.tenant_id, p=plant_id, st=st_id, k=kind, d=delta, a=after, w=work_order_ref, n=note, u=s.user_id)


def stock_set(s: TenantSession, plant_id: UUID, catalog_number: str, *, on_hand: Optional[int] = None,
              min_qty: Optional[int] = None, max_qty: Optional[int] = None, set_max: bool = False,
              bin: Optional[str] = None, unit_cost: Optional[Decimal | float | str] = None,  # noqa: A002
              lead_time_days: Optional[int] = None, vendor: Optional[str] = None, description: Optional[str] = None,
              kind: str = "count", note: Optional[str] = None) -> Stock:
    """Create or update the plant's stock row for a part; a changed ``on_hand`` is a counted movement.

    Fields left as None keep their value (``max_qty`` only changes with ``set_max=True``, so it can be cleared)."""
    require_visible(s, "plant", plant_id)
    raw, base, series = _split(catalog_number)
    cur = one_or_none(s, "select id, on_hand, min_qty, max_qty from spare_stock where plant_id = :p and catalog_number = :b"
                         " and coalesce(series, '') = coalesce(:se, '')", p=plant_id, b=base, se=series)
    oh = _int("on_hand", on_hand, none_ok=True, hi=10_000_000)
    mn = _int("min_qty", min_qty, none_ok=True, hi=10_000_000)
    mx = _int("max_qty", max_qty, none_ok=True, hi=10_000_000)
    lt = _int("lead_time_days", lead_time_days, none_ok=True, hi=3650)
    cost = None if unit_cost in (None, "") else Decimal(str(unit_cost))
    if cost is not None and cost < 0:
        raise _bad("unit_cost", "unit cost cannot be negative")
    final_min = mn if mn is not None else (cur.min_qty if cur else 0)
    final_max = mx if set_max or mx is not None else (cur.max_qty if cur else None)
    if final_max is not None and final_max < final_min:
        raise _bad("max_qty", "max cannot be below min")
    if cur is None:
        sid = uuid7()
        execute(s, "insert into spare_stock (id, tenant_id, plant_id, vendor, raw_catalog_number, catalog_number, series,"
                   " description, on_hand, min_qty, max_qty, bin, unit_cost, lead_time_days)"
                   " values (:id, :t, :p, :v, :raw, :b, :se, :d, :oh, :mn, :mx, :bin, :c, :lt)",
                id=sid, t=s.tenant_id, p=plant_id, v=(vendor or "").strip()[:120], raw=raw, b=base, se=series,
                d=(description or "").strip()[:300] or None, oh=oh or 0, mn=final_min, mx=final_max,
                bin=(bin or "").strip()[:80] or None, c=cost, lt=lt)
        _move(s, sid, plant_id, kind, oh or 0, oh or 0, note=note)
    else:
        sid = cur.id
        sets, p = ["updated_at = now()"], {"id": sid}
        for col, val, given in (("on_hand", oh, oh is not None), ("min_qty", mn, mn is not None),
                                ("max_qty", mx, set_max or mx is not None), ("bin", (bin or "").strip()[:80] or None, bin is not None),
                                ("unit_cost", cost, cost is not None), ("lead_time_days", lt, lt is not None),
                                ("vendor", (vendor or "").strip()[:120], vendor is not None),
                                ("description", (description or "").strip()[:300] or None, description is not None)):
            if given:
                sets.append(f"{col} = :{col}"); p[col] = val
        execute(s, f"update spare_stock set {', '.join(sets)} where id = :id", **p)
        if oh is not None and oh != cur.on_hand:
            _move(s, sid, plant_id, kind, oh - cur.on_hand, oh, note=note)
    return stock_get(s, sid)


def stock_import(s: TenantSession, plant_id: UUID, items: Sequence[dict[str, Any]]) -> tuple[int, list[dict[str, Any]]]:
    """Upsert rows from a storeroom/CMMS CSV. Returns (written, rejected[{row, reason}]); one bad row does not stop the rest."""
    if len(items) > MAX_ROWS:
        raise _bad("rows", f"at most {MAX_ROWS} rows per import", limit=MAX_ROWS)
    written, rejected = 0, []
    for i, it in enumerate(items, start=1):
        try:
            with s.conn.begin_nested():
                stock_set(s, plant_id, it.get("catalog_number") or "", on_hand=it.get("on_hand"), min_qty=it.get("min_qty"),
                          max_qty=it.get("max_qty"), set_max=it.get("max_qty") is not None, bin=it.get("bin"),
                          unit_cost=it.get("unit_cost"), lead_time_days=it.get("lead_time_days"), vendor=it.get("vendor"),
                          description=it.get("description"), kind="import", note="CSV import")
            written += 1
        except (StoreInvalidInput, ArithmeticError, ValueError) as e:
            rejected.append({"row": it.get("row", i), "reason": str(e)})
    return written, rejected


@dataclass(frozen=True)
class Movement:
    id: UUID
    kind: str
    delta: int
    on_hand_after: int
    work_order_ref: Optional[str]
    note: Optional[str]
    created_at: datetime


def movements(s: TenantSession, stock_id: UUID, limit: int = 100) -> list[Movement]:
    stock_get(s, stock_id)
    return [Movement(r.id, r.kind, r.delta, r.on_hand_after, r.work_order_ref, r.note, r.created_at)
            for r in rows(s, "select id, kind, delta, on_hand_after, work_order_ref, note, created_at from spare_movement"
                             " where stock_id = :s order by created_at desc, id desc limit :n", s=stock_id,
                          n=max(1, min(limit, 500)))]


# ---- reservations ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Reservation:
    id: UUID
    plant_id: UUID
    stock_id: UUID
    catalog_number: str
    series: Optional[str]
    bin: Optional[str]
    work_order_ref: str
    qty: int
    status: str
    created_at: datetime
    closed_at: Optional[datetime]


_RES_SQL = ("select r.id, r.plant_id, r.stock_id, st.catalog_number, st.series, st.bin, r.work_order_ref, r.qty, r.status,"
            " r.created_at, r.closed_at from spare_reservation r join spare_stock st on st.id = r.stock_id")


def _res(r) -> Reservation:
    return Reservation(r.id, r.plant_id, r.stock_id, r.catalog_number, r.series, r.bin, r.work_order_ref, r.qty,
                       r.status, r.created_at, r.closed_at)


def _order_ref(ref: str) -> str:
    ref = (ref or "").strip()
    if not ref or len(ref) > 80:
        raise _bad("work_order_ref", "work order reference is required (max 80 characters)")
    return ref


def reserve(s: TenantSession, stock_id: UUID, work_order_ref: str, qty: int) -> Reservation:
    """Hold ``qty`` of the part for the order. Refused (422) when fewer are available."""
    ref, n = _order_ref(work_order_ref), _int("qty", qty, lo=1)
    # Lock the stock row so two reservations cannot both take the last unit.
    st = one_or_none(s, "select id, plant_id, on_hand from spare_stock where id = :id for update", id=stock_id)
    if st is None:
        raise StoreNotFound(f"spare_stock {stock_id} not found", details={"table": "spare_stock", "id": str(stock_id)})
    held = one_or_none(s, "select coalesce(sum(qty), 0)::int as n from spare_reservation where stock_id = :id and status = 'reserved'",
                       id=stock_id).n
    avail = max(0, st.on_hand - held)
    if n > avail:
        raise _bad("qty", f"only {avail} available ({st.on_hand} on hand, {held} reserved)", available=avail)
    rid = uuid7()
    execute(s, "insert into spare_reservation (id, tenant_id, plant_id, stock_id, work_order_ref, qty, reserved_by)"
               " values (:id, :t, :p, :st, :w, :q, :u)", id=rid, t=s.tenant_id, p=st.plant_id, st=stock_id, w=ref, q=n, u=s.user_id)
    _move(s, stock_id, st.plant_id, "reserve", 0, st.on_hand, work_order_ref=ref, note=f"reserved {n}")
    return _res(one_or_none(s, _RES_SQL + " where r.id = :id", id=rid))


def release(s: TenantSession, reservation_id: UUID) -> Reservation:
    """Give a reservation back (the order was cancelled or the part not needed). On-hand is unchanged."""
    r = one_or_none(s, "update spare_reservation set status = 'released', closed_at = now() where id = :id"
                       " and status = 'reserved' returning id, stock_id, plant_id, work_order_ref, qty", id=reservation_id)
    if r is None:
        cur = one_or_none(s, "select status from spare_reservation where id = :id", id=reservation_id)
        if cur is None:
            raise StoreNotFound(f"spare_reservation {reservation_id} not found",
                                details={"table": "spare_reservation", "id": str(reservation_id)})
        raise StoreInvalidInput(f"reservation is already {cur.status}", details={"field": "status", "status": cur.status})
    on_hand = one_or_none(s, "select on_hand from spare_stock where id = :id", id=r.stock_id).on_hand
    _move(s, r.stock_id, r.plant_id, "release", 0, on_hand, work_order_ref=r.work_order_ref, note=f"released {r.qty}")
    return _res(one_or_none(s, _RES_SQL + " where r.id = :id", id=reservation_id))


def close_order(s: TenantSession, work_order_ref: str) -> list[Reservation]:
    """The order closed: every open reservation is consumed and on-hand drops by its quantity. Safe to call twice."""
    ref = _order_ref(work_order_ref)
    out = []
    for r in rows(s, "select id, stock_id, plant_id, qty from spare_reservation where work_order_ref = :w and status = 'reserved'"
                     " order by created_at, id for update", w=ref):
        on_hand = one_or_none(s, "update spare_stock set on_hand = greatest(0, on_hand - :q), updated_at = now() where id = :id"
                                 " returning on_hand", q=r.qty, id=r.stock_id).on_hand
        execute(s, "update spare_reservation set status = 'consumed', closed_at = now() where id = :id", id=r.id)
        _move(s, r.stock_id, r.plant_id, "consume", -r.qty, on_hand, work_order_ref=ref, note=f"used {r.qty}")
        out.append(_res(one_or_none(s, _RES_SQL + " where r.id = :id", id=r.id)))
    return out


def reservations_for_order(s: TenantSession, work_order_ref: str) -> list[Reservation]:
    ref = _order_ref(work_order_ref)
    return [_res(r) for r in rows(s, _RES_SQL + " where r.work_order_ref = :w order by r.created_at, r.id limit :n",
                                  w=ref, n=MAX_ROWS)]


def reservations_for_plant(s: TenantSession, plant_id: UUID, *, open_only: bool = True) -> list[Reservation]:
    require_visible(s, "plant", plant_id)
    return [_res(r) for r in rows(s, _RES_SQL + " where r.plant_id = :p and (not :o or r.status = 'reserved')"
                                                " order by r.created_at desc, r.id limit :n", p=plant_id, o=open_only, n=MAX_ROWS)]
