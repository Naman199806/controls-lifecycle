"""Device repository: the installed base of one machine, written by ingest."""
from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from parser import Device, normalize_catalog_number

from ._sql import one_or_none, paged_by_id, require_visible
from .errors import StoreInvalidInput, StoreNotFound
from .models import StoredDevice
from .pagination import Page
from .session import TenantSession

_COLS = ("id, machine_id, name, raw_catalog_number, vendor, firmware, parent_name, slot, "
         "address, keying, inhibited, is_controller, source, source_document_id, confidence, "
         "catalog_part_id")
_SELECT = f"select {_COLS} from device"

# document.kind -> device.source (device.source has a narrower check constraint)
_SOURCE_BY_DOC_KIND = {"l5x": "l5x", "aml": "aml", "gxworks_csv": "gxworks_csv", "photo": "photo",
                       "fanuc_ls": "fanuc_ls", "abb_rapid": "abb_rapid"}
# Must match the CHECK constraint on device.source (latest: db/migrations/0018). A test keeps them in sync.
DEVICE_SOURCES = frozenset({"l5x", "aml", "gxworks_csv", "photo", "nameplate_photo", "scan", "manual",
                            "fanuc_ls", "abb_rapid", "robot_alarm_csv"})

_UPSERT = f"""
insert into device (tenant_id, machine_id, name, raw_catalog_number, vendor, firmware,
                    parent_name, slot, address, keying, inhibited, is_controller,
                    source, source_document_id)
values (:t, :m, :name, :raw, :vendor, :fw, :parent, :slot, :addr, :keying, :inh, :ctl,
        :source, :doc)
on conflict (machine_id, name) do update set
  raw_catalog_number = excluded.raw_catalog_number,
  vendor = excluded.vendor,
  firmware = excluded.firmware,
  parent_name = excluded.parent_name,
  slot = excluded.slot,
  address = excluded.address,
  keying = excluded.keying,
  inhibited = excluded.inhibited,
  is_controller = excluded.is_controller,
  source = excluded.source,
  source_document_id = excluded.source_document_id
returning {_COLS}
"""


def _map(r) -> StoredDevice:
    base, series = normalize_catalog_number(r.raw_catalog_number or "")
    dev = Device(
        name=r.name or "", catalog_number=base, series=series,
        raw_catalog_number=r.raw_catalog_number, vendor=r.vendor or "",
        firmware=r.firmware, parent=r.parent_name, slot=r.slot, address=r.address,
        keying=r.keying, inhibited=r.inhibited, is_controller=r.is_controller,
    )
    return StoredDevice(
        id=r.id, machine_id=r.machine_id, device=dev, source=r.source,
        source_document_id=r.source_document_id, confidence=float(r.confidence),
        catalog_part_id=r.catalog_part_id,
    )


def _source_for(s: TenantSession, document_id: UUID | None, source: str | None) -> str:
    if document_id is None:
        return source or "manual"
    r = one_or_none(s, "select kind from document where id = :id", id=document_id)
    if r is None:
        raise StoreNotFound(f"document {document_id} not found",
                            details={"table": "document", "id": str(document_id)})
    return source or _SOURCE_BY_DOC_KIND.get(r.kind, "manual")


def _check_source(src: str) -> str:
    if src not in DEVICE_SOURCES:
        raise StoreInvalidInput(f"unknown device source {src!r}",
                                details={"source": src, "allowed": sorted(DEVICE_SOURCES)})
    return src


def upsert_from_ingest(s: TenantSession, machine_id: UUID, document_id: UUID | None,
                       devices: Iterable[Device], *, source: str | None = None) -> list[StoredDevice]:
    """Insert or update devices on a machine. Idempotent by (machine_id, name)."""
    require_visible(s, "machine", machine_id)
    src = _check_source(_source_for(s, document_id, source))
    out: list[StoredDevice] = []
    for d in devices:
        r = one_or_none(
            s, _UPSERT, t=s.tenant_id, m=machine_id, name=d.name, raw=d.raw_catalog_number,
            vendor=d.vendor, fw=d.firmware, parent=d.parent, slot=d.slot, addr=d.address,
            keying=d.keying, inh=d.inhibited, ctl=d.is_controller, source=src, doc=document_id,
        )
        out.append(_map(r))
    return out


def get(s: TenantSession, device_id: UUID) -> StoredDevice:
    r = one_or_none(s, _SELECT + " where id = :id", id=device_id)
    if r is None:
        raise StoreNotFound(f"device {device_id} not found",
                            details={"table": "device", "id": str(device_id)})
    return _map(r)


def list_by_machine(s: TenantSession, machine_id: UUID, cursor: str | None = None,
                    limit: int | None = None) -> Page[StoredDevice]:
    return paged_by_id(s, "device", _SELECT, ["machine_id = :m"], {"m": machine_id},
                       cursor, limit, _map)


def list_installed(s: TenantSession, cursor: str | None = None,
                   limit: int | None = None) -> Page[tuple[StoredDevice, str, str]]:
    """Every stored device of the tenant with the names of its machine and line (brief 329, Installed base)."""
    select = ("select * from (select d.*, m.name as machine_name, l.name as line_name from device d "
              "join machine m on m.id = d.machine_id join line l on l.id = m.line_id) dm")
    return paged_by_id(s, "installed_device", select, [], {}, cursor, limit,
                       lambda r: (_map(r), r.machine_name, r.line_name))


