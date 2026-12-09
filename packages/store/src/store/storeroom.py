"""Storeroom repository: a storeroom and its full item list (replaced per import)."""
from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from parser import StoreroomItem, normalize_catalog_number

from ._sql import execute, one_or_none, paged_by_id, require_visible
from .errors import StoreNotFound
from .models import Storeroom, StoredStoreroomItem
from .pagination import Page
from .session import TenantSession

_ITEM_COLS = ("id, storeroom_id, raw_part_number, raw_description, manufacturer, quantity, "
              "bin, min_qty, unit_cost, match_status, catalog_part_id")
_ITEM_SELECT = f"select {_ITEM_COLS} from storeroom_item"


def _map_room(r) -> Storeroom:
    return Storeroom(id=r.id, name=r.name, plant_id=r.plant_id)


def _map_item(r) -> StoredStoreroomItem:
    raw = r.raw_part_number or ""
    base, series = normalize_catalog_number(raw)
    item = StoreroomItem(
        catalog_number=base, raw_catalog_number=raw, series=series,
        description=r.raw_description, manufacturer=r.manufacturer, qty_on_hand=r.quantity,
        bin_location=r.bin, min_qty=r.min_qty, unit_cost=r.unit_cost,
    )
    return StoredStoreroomItem(id=r.id, storeroom_id=r.storeroom_id, item=item,
                               match_status=r.match_status, catalog_part_id=r.catalog_part_id)


def create(s: TenantSession, name: str, plant_id: UUID | None = None) -> Storeroom:
    if plant_id is not None:
        require_visible(s, "plant", plant_id)
    r = one_or_none(s, "insert into storeroom (tenant_id, plant_id, name) values (:t, :p, :n) "
                       "returning id, name, plant_id", t=s.tenant_id, p=plant_id, n=name)
    return _map_room(r)


def get(s: TenantSession, storeroom_id: UUID) -> Storeroom:
    r = one_or_none(s, "select id, name, plant_id from storeroom where id = :id", id=storeroom_id)
    if r is None:
        raise StoreNotFound(f"storeroom {storeroom_id} not found",
                            details={"table": "storeroom", "id": str(storeroom_id)})
    return _map_room(r)


def list_for_plant(s: TenantSession, plant_id: UUID, cursor: str | None = None,
                   limit: int | None = None) -> Page[Storeroom]:
    """A plant's storerooms, oldest id first (empty when it has none yet)."""
    require_visible(s, "plant", plant_id)
    return paged_by_id(s, "storeroom", "select id, name, plant_id from storeroom", ["plant_id = :p"],
                       {"p": plant_id}, cursor, limit, _map_room)


def replace_items(s: TenantSession, storeroom_id: UUID, items: Iterable[StoreroomItem],
                  *, document_id: UUID | None = None) -> int:
    """Replace every item of the storeroom with ``items``. Returns the count written."""
    require_visible(s, "storeroom", storeroom_id)
    if document_id is not None:
        require_visible(s, "document", document_id)
    execute(s, "delete from storeroom_item where storeroom_id = :r", r=storeroom_id)
    n = 0
    for it in items:
        execute(
            s,
            "insert into storeroom_item (tenant_id, storeroom_id, raw_part_number, raw_description,"
            " manufacturer, quantity, bin, min_qty, unit_cost, source_document_id)"
            " values (:t, :r, :pn, :d, :mf, :q, :b, :mn, :c, :doc)",
            t=s.tenant_id, r=storeroom_id, pn=it.raw_catalog_number, d=it.description,
            mf=it.manufacturer, q=it.qty_on_hand, b=it.bin_location, mn=it.min_qty,
            c=it.unit_cost, doc=document_id,
        )
        n += 1
    return n


def list(s: TenantSession, storeroom_id: UUID, cursor: str | None = None,  # noqa: A001
         limit: int | None = None) -> Page[StoredStoreroomItem]:
    return paged_by_id(s, "storeroom_item", _ITEM_SELECT, ["storeroom_id = :r"],
                       {"r": storeroom_id}, cursor, limit, _map_item)
