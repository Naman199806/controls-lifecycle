"""A machine's uploaded manuals and how far their scanned pages have been read (brief 332), table machine_manual."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .session import TenantSession

_COLS = ("id, machine_id, document_id, page_count, pages_read, text_pages, scan_pages, scan_done, scan_failed, "
         "scan_state, parts_found, codes_found, carry_parts, carry_faults, updated_at, unread_tables")


@dataclass(frozen=True)
class MachineManualScan:
    id: UUID
    machine_id: UUID
    document_id: UUID
    page_count: int
    pages_read: int
    text_pages: int
    scan_pages: tuple[int, ...]
    scan_done: int
    scan_failed: int
    scan_state: str                 # none | reading | done | unavailable
    parts_found: int
    codes_found: int
    carry_parts: Optional[str]
    carry_faults: Optional[str]
    updated_at: datetime
    unread_tables: tuple[dict, ...] = ()   # {"page", "reason"}: looks like a table, gave no rows (brief 348)


def _row(r) -> MachineManualScan:
    return MachineManualScan(**{**{c: getattr(r, c) for c in _COLS.split(", ")}, "scan_pages": tuple(r.scan_pages or ()),
                                "unread_tables": tuple(r.unread_tables or ())})


def register(s: TenantSession, machine_id: UUID, document_id: UUID, *, page_count: int, pages_read: int,
             text_pages: int, scan_pages: list[int]) -> tuple[MachineManualScan, bool]:
    """Record a manual of a machine. Returns (row, start): ``start`` is True when its scanned pages have to be
    read now. The same file uploaded again keeps its progress; one that could not be read before is tried again."""
    require_visible(s, "machine", machine_id)
    require_visible(s, "document", document_id)
    r = one_or_none(
        s,
        "insert into machine_manual (tenant_id, machine_id, document_id, page_count, pages_read, text_pages, "
        "scan_pages, scan_state) values (:t, :m, :d, :pc, :pr, :tp, :sp, :st) "
        f"on conflict on constraint machine_manual_uniq do nothing returning {_COLS}",
        t=s.tenant_id, m=machine_id, d=document_id, pc=page_count, pr=pages_read, tp=text_pages,
        sp=list(scan_pages), st="reading" if scan_pages else "none")
    if r is not None:
        return _row(r), bool(scan_pages)
    r = one_or_none(
        s, "update machine_manual set scan_state = 'reading', updated_at = now() where machine_id = :m and "
           f"document_id = :d and scan_state = 'unavailable' returning {_COLS}", m=machine_id, d=document_id)
    if r is not None:
        return _row(r), True
    return get(s, machine_id, document_id), False


def get(s: TenantSession, machine_id: UUID, document_id: UUID) -> Optional[MachineManualScan]:
    r = one_or_none(s, f"select {_COLS} from machine_manual where machine_id = :m and document_id = :d",
                    m=machine_id, d=document_id)
    return None if r is None else _row(r)


def list_for_machine(s: TenantSession, machine_id: UUID, limit: int = 500) -> list[MachineManualScan]:
    require_visible(s, "machine", machine_id)
    return [_row(r) for r in rows(s, f"select {_COLS} from machine_manual where machine_id = :m "
                                     "order by created_at desc, id limit :lim", m=machine_id, lim=limit)]


def advance(s: TenantSession, id_: UUID, *, expected_done: int, failed: bool = False, parts: int = 0,
            codes: int = 0, carry_parts: Optional[str] = None, carry_faults: Optional[str] = None,
            unread: Optional[str] = None) -> bool:
    """One scanned page was tried. False when another run already counted it (the caller drops its rows)."""
    return execute(
        s,
        "update machine_manual set scan_done = scan_done + 1, scan_failed = scan_failed + :f, "
        "parts_found = parts_found + :p, codes_found = codes_found + :c, carry_parts = :cp, carry_faults = :cf, "
        "scan_state = case when scan_done + 1 >= cardinality(scan_pages) then 'done' else 'reading' end, "
        "unread_tables = case when cast(:u as text) is null then unread_tables else unread_tables || "
        "jsonb_build_object('page', scan_pages[scan_done + 1], 'reason', cast(:u as text)) end, "
        "updated_at = now() where id = :id and scan_done = :n and scan_state = 'reading'",
        id=id_, n=expected_done, f=int(failed), p=parts, c=codes, cp=carry_parts, cf=carry_faults, u=unread) == 1


def set_state(s: TenantSession, id_: UUID, state: str) -> None:
    execute(s, "update machine_manual set scan_state = :st, updated_at = now() where id = :id", id=id_, st=state)


__all__ = ["MachineManualScan", "advance", "get", "list_for_machine", "register", "set_state"]
