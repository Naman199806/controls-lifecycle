"""Rows that describe a stored picture, kept true when the one-off clean-up rewrites its bytes (brief 323).

Service role only: the job runs with nobody signed in. Updates are keyed by company and storage ref, and do nothing
when the row already says the right size and hash, so running the job again changes nothing.
"""
from __future__ import annotations

from uuid import UUID

from ._sql import execute, rows
from .session import ServiceSession

# (table, ref column): each also has sha256 and size_bytes.
_HASHED = (("library_revision", "file_ref"), ("workspace_item", "file_ref"), ("change_request_item", "file_ref"))


def tenant_ids(s: ServiceSession) -> list[UUID]:
    return [r.id for r in rows(s, "select id from tenant order by id")]


def record_cleaned(s: ServiceSession, tenant_id: UUID, ref: str, sha256: str, size: int) -> None:
    """Point every row about the file ``ref`` at its new size and hash."""
    p = {"t": tenant_id, "r": ref, "h": sha256, "n": size}
    execute(s, "update document set size_bytes = :n where tenant_id = :t and storage_path = :r "
               "and size_bytes is distinct from :n", **p)
    # (tenant_id, sha256) is unique: two uploads that differed only in hidden data keep the old hash on one of them.
    execute(s, "update document d set sha256 = :h where d.tenant_id = :t and d.storage_path = :r "
               "and d.sha256 is distinct from :h and not exists (select 1 from document o "
               "where o.tenant_id = :t and o.sha256 = :h and o.id <> d.id)", **p)
    for table, column in _HASHED:
        execute(s, f"update {table} set sha256 = :h, size_bytes = :n where tenant_id = :t and {column} = :r "
                   "and (sha256 is distinct from :h or size_bytes is distinct from :n)", **p)
    execute(s, "update ticket_attachment set size_bytes = :n where tenant_id = :t and storage_key = :r "
               "and size_bytes <> :n", **p)


def screenshots(s: ServiceSession, tenant_id: UUID, after: UUID | None = None, limit: int = 100) -> list[tuple[UUID, str]]:
    """Papercut screenshots are data URLs kept in the database, a page at a time."""
    got = rows(s, "select id, screenshot from papercut where tenant_id = :t and screenshot is not null "
                  "and (cast(:a as uuid) is null or id > :a) order by id limit :l", t=tenant_id, a=after, l=limit)
    return [(r.id, r.screenshot) for r in got]


def set_screenshot(s: ServiceSession, tenant_id: UUID, papercut_id: UUID, url: str) -> None:
    execute(s, "update papercut set screenshot = :u where tenant_id = :t and id = :i", t=tenant_id, i=papercut_id,
            u=url)


__all__ = ["record_cleaned", "screenshots", "set_screenshot", "tenant_ids"]
