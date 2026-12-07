"""Shared catalog writes (service role): lifecycle records and successor links.

Only confirmed facts reach the catalog, and every one carries the URL it came from:
``source_url`` is required here even where the column allows null. Callers open a
``service_session``; tenant sessions can only read the catalog (RLS).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from parser import normalize_catalog_number

from ._sql import Session, one_or_none, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import ServiceSession

# Must match the CHECK constraint on lifecycle_record.status (db/migrations/0001).
LIFECYCLE_STATUSES = frozenset({"active", "active_mature", "end_of_life", "discontinued", "unknown"})
# Must match the CHECK constraint on successor_link.kind (db/migrations/0001).
SUCCESSOR_KINDS = frozenset({"drop_in", "needs_program_change", "needs_rewire", "needs_migration"})


@dataclass(frozen=True)
class LifecycleRecord:
    id: UUID
    catalog_part_id: UUID
    status: str
    last_time_buy: date | None
    end_of_service: date | None
    source_url: str
    checked_on: date


@dataclass(frozen=True)
class SuccessorLink:
    id: UUID
    from_part_id: UUID
    to_part_id: UUID
    kind: str
    source_url: str | None


def _require_source(source_url: str | None) -> str:
    url = (source_url or "").strip()
    if not url:
        raise StoreInvalidInput("source_url is required for catalog writes", details={"field": "source_url"})
    if not url.lower().startswith(("https://", "http://")):
        raise StoreInvalidInput("source_url must be an http(s) URL", details={"field": "source_url"})
    return url


def _require_text(value: str, field_name: str) -> str:
    value = (value or "").strip()
    if not value:
        raise StoreInvalidInput(f"{field_name} is required", details={"field": field_name})
    return value


def ensure_manufacturer(s: ServiceSession, name: str) -> UUID:
    name = _require_text(name, "manufacturer")
    r = one_or_none(
        s, "insert into manufacturer (name) values (:n) on conflict (name) do update set name = excluded.name "
           "returning id", n=name)
    return r.id


def ensure_part(s: ServiceSession, manufacturer: str, catalog_number: str) -> UUID:
    """The catalog_part id for a normalized catalog number (base + series), created if missing."""
    base, series = normalize_catalog_number(_require_text(catalog_number, "catalog_number"))
    mid = ensure_manufacturer(s, manufacturer)
    r = one_or_none(
        s, "select id from catalog_part where manufacturer_id = :m and catalog_number = :c "
           "and series is not distinct from :ser order by created_at limit 1",
        m=mid, c=base, ser=series)
    if r is not None:
        return r.id
    return one_or_none(
        s, "insert into catalog_part (manufacturer_id, catalog_number, series) values (:m, :c, :ser) returning id",
        m=mid, c=base, ser=series).id


_LC_COLS = "id, catalog_part_id, status, last_time_buy, end_of_service, source_url, checked_on"


def _lc(r) -> LifecycleRecord:
    return LifecycleRecord(id=r.id, catalog_part_id=r.catalog_part_id, status=r.status,
                           last_time_buy=r.last_time_buy, end_of_service=r.end_of_service,
                           source_url=r.source_url, checked_on=r.checked_on)


def record_lifecycle(
    s: ServiceSession, *, manufacturer: str, catalog_number: str, status: str, source_url: str,
    last_time_buy: date | None = None, end_of_service: date | None = None,
) -> LifecycleRecord:
    """Append a lifecycle record for a part (history is kept; the newest ``checked_on`` wins)."""
    url = _require_source(source_url)
    if status not in LIFECYCLE_STATUSES:
        raise StoreInvalidInput(f"unknown lifecycle status {status!r}",
                                details={"status": status, "allowed": sorted(LIFECYCLE_STATUSES)})
    part = ensure_part(s, manufacturer, catalog_number)
    r = one_or_none(
        s, "insert into lifecycle_record (catalog_part_id, status, last_time_buy, end_of_service, source_url) "
           f"values (:p, :st, :ltb, :eos, :u) returning {_LC_COLS}",
        p=part, st=status, ltb=last_time_buy, eos=end_of_service, u=url)
    return _lc(r)


def link_successor(
    s: ServiceSession, *, from_part_id: UUID, to_part_id: UUID, kind: str, source_url: str,
) -> SuccessorLink:
    """Create or update the link from one part to its successor, with its source."""
    url = _require_source(source_url)
    if kind not in SUCCESSOR_KINDS:
        raise StoreInvalidInput(f"unknown successor kind {kind!r}",
                                details={"kind": kind, "allowed": sorted(SUCCESSOR_KINDS)})
    if from_part_id == to_part_id:
        raise StoreInvalidInput("a part cannot succeed itself", details={"part_id": str(from_part_id)})
    r = one_or_none(
        s, "insert into successor_link (from_part_id, to_part_id, kind, source_url) values (:f, :t, :k, :u) "
           "on conflict (from_part_id, to_part_id) do update set kind = excluded.kind, "
           "source_url = excluded.source_url returning id, from_part_id, to_part_id, kind, source_url",
        f=from_part_id, t=to_part_id, k=kind, u=url)
    return SuccessorLink(id=r.id, from_part_id=r.from_part_id, to_part_id=r.to_part_id, kind=r.kind,
                         source_url=r.source_url)


def get_lifecycle(s: ServiceSession, record_id: UUID) -> LifecycleRecord:
    r = one_or_none(s, f"select {_LC_COLS} from lifecycle_record where id = :id", id=record_id)
    if r is None:
        raise StoreNotFound(f"lifecycle_record {record_id} not found",
                            details={"table": "lifecycle_record", "id": str(record_id)})
    return _lc(r)


def catalog_numbers_with_lifecycle(s: Session, manufacturer: str) -> set[str]:
    """Normalized base catalog numbers of ``manufacturer`` that already have a lifecycle record.

    Only confirmed facts reach the catalog, so this is the set a bootstrap run can skip.
    Readable from a tenant session (catalog_read policy) or the service role.
    """
    name = _require_text(manufacturer, "manufacturer")
    return {r.catalog_number for r in rows(
        s, "select distinct p.catalog_number from catalog_part p "
           "join manufacturer m on m.id = p.manufacturer_id "
           "join lifecycle_record l on l.catalog_part_id = p.id where m.name = :n", n=name)}


def latest_lifecycle(s: Session, part_ids: "list[UUID] | tuple[UUID, ...]") -> dict[UUID, LifecycleRecord]:
    """Newest lifecycle record per catalog part (read-only; works in tenant or service sessions)."""
    ids = list(dict.fromkeys(part_ids))
    if not ids:
        return {}
    found = rows(
        s, f"select distinct on (catalog_part_id) {_LC_COLS} from lifecycle_record "
           "where catalog_part_id = any(:ids) order by catalog_part_id, checked_on desc, id desc",
        ids=ids)
    return {r.catalog_part_id: _lc(r) for r in found}
