"""Read-only lookups for the free public part page (brief 80).

Reads the shared catalog only (manufacturer, catalog_part, lifecycle_record, successor_link) and
never a tenant table. Everything in the catalog is a confirmed fact with its source: a part shows up
only when it has a lifecycle record, and a successor only when its link cites a source. Unconfirmed
proposals stay in the tenant review queue and are never visible here.

``public_session`` opens a read-only transaction, so this code path cannot write even by mistake.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from parser import normalize_catalog_number
from sqlalchemy import Engine, text

from ._sql import Session, rows
from .catalog import latest_lifecycle
from .errors import StoreInvalidInput
from .session import ServiceSession

#: The only tables this module reads. A test checks the SQL below names nothing else.
CATALOG_TABLES = frozenset({"manufacturer", "catalog_part", "lifecycle_record", "successor_link"})
MAX_QUERY_LENGTH = 40
MAX_RESULTS = 10
MAX_REPLACEMENTS = 10


@dataclass(frozen=True)
class PublicReplacement:
    """A documented successor of a part, with the source of the link and its own newest status."""
    manufacturer: str
    catalog_number: str
    series: str | None
    kind: str
    source_url: str
    status: str | None


@dataclass(frozen=True)
class PublicPart:
    """One catalog part and its newest confirmed lifecycle fact."""
    manufacturer: str
    catalog_number: str
    series: str | None
    category: str | None
    description: str | None
    status: str
    last_time_buy: date | None
    end_of_service: date | None
    source_url: str
    checked_on: date
    replacements: tuple[PublicReplacement, ...] = ()


@contextmanager
def public_session(engine: Engine) -> Iterator[ServiceSession]:
    """One READ ONLY transaction as service_role: the catalog is readable, no write can succeed."""
    with engine.begin() as conn:
        conn.execute(text("set transaction read only"))
        conn.execute(text("set local role service_role"))
        yield ServiceSession(conn)


def _parse(raw: str) -> tuple[str, str | None]:
    value = (raw or "").strip()
    if not value:
        raise StoreInvalidInput("catalog number is required", details={"field": "catalog_number"})
    if len(value) > MAX_QUERY_LENGTH:
        raise StoreInvalidInput(f"catalog number is longer than {MAX_QUERY_LENGTH} characters",
                                details={"field": "catalog_number", "max_length": MAX_QUERY_LENGTH})
    return normalize_catalog_number(value)


_PARTS_SQL = """
select * from (
  select distinct on (p.id) p.id, m.name as manufacturer, p.catalog_number, p.series, p.category,
         p.description, l.status, l.last_time_buy, l.end_of_service, l.source_url, l.checked_on
  from catalog_part p
  join manufacturer m on m.id = p.manufacturer_id
  join lifecycle_record l on l.catalog_part_id = p.id
  where p.catalog_number = :c
    and (cast(:ser as text) is null or p.series = :ser or p.series is null)
  order by p.id, l.checked_on desc, l.id desc
) x
order by (x.series is not distinct from cast(:ser as text)) desc, x.manufacturer, x.series nulls first
limit :lim
"""

_SUCCESSORS_SQL = """
select sl.from_part_id, sl.to_part_id, sl.kind, sl.source_url, p.catalog_number, p.series,
       m.name as manufacturer
from successor_link sl
join catalog_part p on p.id = sl.to_part_id
join manufacturer m on m.id = p.manufacturer_id
where sl.from_part_id = any(:ids) and sl.source_url is not null
order by sl.from_part_id, p.catalog_number, p.series nulls first
"""


def lookup(s: Session, catalog_number: str) -> list[PublicPart]:
    """Parts matching a catalog number (normalized), newest confirmed fact first. Empty list on a miss.

    With a series ("1756-L61/B") the series-B part and the series-less part match; without one,
    every series of the base number matches. Exact match only: no prefix or wildcard search.
    """
    base, series = _parse(catalog_number)
    found = rows(s, _PARTS_SQL, c=base, ser=series, lim=MAX_RESULTS)
    if not found:
        return []
    ids: list[UUID] = [r.id for r in found]
    links = rows(s, _SUCCESSORS_SQL, ids=ids)
    status = latest_lifecycle(s, [r.to_part_id for r in links])
    by_part: dict[UUID, list[PublicReplacement]] = {}
    for r in links:
        bucket = by_part.setdefault(r.from_part_id, [])
        if len(bucket) < MAX_REPLACEMENTS:
            rec = status.get(r.to_part_id)
            bucket.append(PublicReplacement(
                manufacturer=r.manufacturer, catalog_number=r.catalog_number, series=r.series, kind=r.kind,
                source_url=r.source_url, status=None if rec is None else rec.status))
    return [PublicPart(manufacturer=r.manufacturer, catalog_number=r.catalog_number, series=r.series,
                       category=r.category, description=r.description, status=r.status,
                       last_time_buy=r.last_time_buy, end_of_service=r.end_of_service, source_url=r.source_url,
                       checked_on=r.checked_on, replacements=tuple(by_part.get(r.id, ())))
            for r in found]
