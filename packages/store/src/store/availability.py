"""Part availability: for a list of catalog numbers, what is on the shelf, where it is installed, its lifecycle.

One bounded read for a whole screen (brief 90): every storeroom row of the tenant whose part number has the
same base catalog number (with bin, plant and min qty), every installed device with that base number (with
machine and plant), and the newest confirmed lifecycle record with its source. RLS scopes all of it to the
caller's tenant.

Counting follows the spares rule and ``api.routes.risk.shelf_count``: same base catalog number, and when
both sides name a series it must be the same. Stock in another series is returned apart and never counted.
Nothing here decides whether a part is compatible or safe to install. Read-only toward plant systems.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from parser import normalize_catalog_number

from ._sql import rows
from .errors import StoreInvalidInput
from .session import TenantSession

MAX_PARTS = 200
MAX_CATALOG_LEN = 100
MAX_SHELF_ROWS = 20_000
MAX_INSTALLED_ROWS = 20_000


@dataclass(frozen=True)
class PartKey:
    requested: str               # as asked (trimmed)
    catalog_number: str          # normalized base
    series: str | None


@dataclass(frozen=True)
class ShelfRow:
    """One storeroom row (not summed: each row keeps its bin)."""
    storeroom_id: UUID
    storeroom_name: str
    plant_id: UUID | None
    plant_name: str | None
    bin: str | None
    raw_catalog_number: str
    manufacturer: str | None
    quantity: int
    min_qty: int | None

    @property
    def key(self) -> tuple[str, str | None]:
        return normalize_catalog_number(self.raw_catalog_number)


@dataclass(frozen=True)
class InstalledRow:
    device_id: UUID
    device_name: str | None
    machine_id: UUID
    machine_name: str
    plant_id: UUID
    plant_name: str
    raw_catalog_number: str
    vendor: str | None

    @property
    def key(self) -> tuple[str, str | None]:
        return normalize_catalog_number(self.raw_catalog_number)


@dataclass(frozen=True)
class LifecycleFact:
    """Newest confirmed lifecycle record of one catalog part (base + series); always has its source."""
    catalog_number: str
    series: str | None
    manufacturer: str
    status: str
    source_url: str
    checked_on: date | None
    last_time_buy: date | None


@dataclass(frozen=True)
class PartStock:
    key: PartKey
    shelf: tuple[ShelfRow, ...]          # counted: same base, compatible series (quantities clamped at 0)
    other_series: tuple[ShelfRow, ...]   # same base, another series: never counted as a spare
    installed: tuple[InstalledRow, ...]
    lifecycle: LifecycleFact | None      # None = no confirmed record (never guessed)


def request_keys(catalog_numbers: Iterable[str]) -> list[PartKey]:
    """Normalize, drop blanks and duplicates (first spelling wins), enforce the per-request limit."""
    out: dict[tuple[str, str | None], PartKey] = {}
    for raw in catalog_numbers:
        text = (raw or "").strip()
        if not text:
            continue
        if len(text) > MAX_CATALOG_LEN:
            raise StoreInvalidInput(f"catalog number longer than {MAX_CATALOG_LEN} characters",
                                    details={"field": "catalog_numbers", "limit": MAX_CATALOG_LEN})
        base, series = normalize_catalog_number(text)
        if base and (base, series) not in out:
            out[(base, series)] = PartKey(text, base, series)
    if len(out) > MAX_PARTS:
        raise StoreInvalidInput(f"too many catalog numbers in one request (limit {MAX_PARTS})",
                                details={"field": "catalog_numbers", "limit": MAX_PARTS})
    return list(out.values())


def _series_ok(wanted: str | None, have: str | None) -> bool:
    return not wanted or not have or wanted == have


def _clamped(r: ShelfRow) -> ShelfRow:
    if r.quantity >= 0:
        return r
    return ShelfRow(**{**r.__dict__, "quantity": 0})


def _lifecycle(key: PartKey, by_key: Mapping[tuple[str, str | None], LifecycleFact]) -> LifecycleFact | None:
    if key.series:
        return by_key.get((key.catalog_number, key.series)) or by_key.get((key.catalog_number, None))
    found = [v for (base, _), v in by_key.items() if base == key.catalog_number]
    if not found:
        return None
    return max(found, key=lambda v: (v.checked_on or date.min, v.series is None))


def assemble(keys: Sequence[PartKey], shelf: Iterable[ShelfRow], installed: Iterable[InstalledRow],
             lifecycle: Mapping[tuple[str, str | None], LifecycleFact]) -> list[PartStock]:
    """Pure: rows -> one PartStock per key, in request order."""
    shelf_by_base: dict[str, list[ShelfRow]] = {}
    for r in shelf:
        shelf_by_base.setdefault(r.key[0], []).append(r)
    inst_by_base: dict[str, list[InstalledRow]] = {}
    for d in installed:
        inst_by_base.setdefault(d.key[0], []).append(d)
    out = []
    for k in keys:
        same, other = [], []
        for r in shelf_by_base.get(k.catalog_number, ()):
            (same if _series_ok(k.series, r.key[1]) else other).append(_clamped(r))
        inst = [d for d in inst_by_base.get(k.catalog_number, ()) if _series_ok(k.series, d.key[1])]
        out.append(PartStock(key=k, shelf=tuple(same), other_series=tuple(other), installed=tuple(inst),
                             lifecycle=_lifecycle(k, lifecycle)))
    return out


# ---- SQL ------------------------------------------------------------------------------------

def _like_prefix(base: str) -> str:
    return base.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


_SHELF_SQL = """
select i.storeroom_id, r.name as storeroom_name, r.plant_id, p.name as plant_name, i.bin,
       i.raw_part_number, i.manufacturer, i.quantity, i.min_qty
from storeroom_item i
join storeroom r on r.id = i.storeroom_id
left join plant p on p.id = r.plant_id
where upper(replace(i.raw_part_number, ' ', '')) like any(:prefixes)
order by r.name, i.storeroom_id, i.bin nulls last, i.id
limit :lim
"""

_INSTALLED_SQL = """
select d.id, d.name, d.machine_id, m.name as machine_name, l.plant_id, p.name as plant_name,
       d.raw_catalog_number, d.vendor
from device d
join machine m on m.id = d.machine_id
join line l on l.id = m.line_id
join plant p on p.id = l.plant_id
where d.machine_id is not null and upper(replace(d.raw_catalog_number, ' ', '')) like any(:prefixes)
order by m.name, d.machine_id, d.id
limit :lim
"""

_LIFECYCLE_SQL = """
select distinct on (p.id) p.catalog_number, p.series, mf.name as manufacturer, lr.status, lr.source_url,
       lr.checked_on, lr.last_time_buy
from catalog_part p
join manufacturer mf on mf.id = p.manufacturer_id
join lifecycle_record lr on lr.catalog_part_id = p.id
where p.catalog_number = any(:bases)
order by p.id, lr.checked_on desc, lr.id desc
"""


def _too_many(what: str, limit: int) -> StoreInvalidInput:
    return StoreInvalidInput(f"too many {what} rows for one availability read (limit {limit})",
                             details={"field": what, "limit": limit})


def for_catalog_numbers(s: TenantSession, catalog_numbers: Iterable[str]) -> list[PartStock]:
    """Shelf, installed base and lifecycle for each catalog number (request order, duplicates merged)."""
    keys = request_keys(catalog_numbers)
    if not keys:
        return []
    bases = sorted({k.catalog_number for k in keys})
    prefixes = [_like_prefix(b) for b in bases]
    wanted = set(bases)
    shelf_rows = rows(s, _SHELF_SQL, prefixes=prefixes, lim=MAX_SHELF_ROWS + 1)
    if len(shelf_rows) > MAX_SHELF_ROWS:
        raise _too_many("shelf", MAX_SHELF_ROWS)
    shelf = [ShelfRow(storeroom_id=r.storeroom_id, storeroom_name=r.storeroom_name, plant_id=r.plant_id,
                      plant_name=r.plant_name, bin=r.bin, raw_catalog_number=r.raw_part_number.strip(),
                      manufacturer=r.manufacturer, quantity=int(r.quantity or 0), min_qty=r.min_qty)
             for r in shelf_rows if normalize_catalog_number(r.raw_part_number)[0] in wanted]
    inst_rows = rows(s, _INSTALLED_SQL, prefixes=prefixes, lim=MAX_INSTALLED_ROWS + 1)
    if len(inst_rows) > MAX_INSTALLED_ROWS:
        raise _too_many("installed", MAX_INSTALLED_ROWS)
    installed = [InstalledRow(device_id=r.id, device_name=r.name, machine_id=r.machine_id,
                              machine_name=r.machine_name, plant_id=r.plant_id, plant_name=r.plant_name,
                              raw_catalog_number=r.raw_catalog_number, vendor=r.vendor)
                 for r in inst_rows if normalize_catalog_number(r.raw_catalog_number)[0] in wanted]
    lifecycle: dict[tuple[str, str | None], LifecycleFact] = {}
    for r in rows(s, _LIFECYCLE_SQL, bases=bases):
        fact = LifecycleFact(catalog_number=r.catalog_number, series=r.series, manufacturer=r.manufacturer,
                             status=r.status, source_url=r.source_url, checked_on=r.checked_on,
                             last_time_buy=r.last_time_buy)
        prev = lifecycle.get((r.catalog_number, r.series))
        if prev is None or (fact.checked_on or date.min) > (prev.checked_on or date.min):
            lifecycle[(r.catalog_number, r.series)] = fact
    return assemble(keys, shelf, installed, lifecycle)
