"""What a person picked for one file format when its numbers or dates could be read both ways (brief 394)."""
from __future__ import annotations

from typing import Optional

from ._sql import execute, one_or_none
from .session import TenantSession


def get(s: TenantSession, format_key: str) -> tuple[Optional[str], Optional[str]]:
    """(decimal mark, date order) kept for this file format; None where nothing was picked."""
    if not hasattr(s, "conn"):       # a session without a database (route tests) has nothing kept
        return (None, None)
    r = one_or_none(s, "select decimal_mark, date_order from import_reading_choice where format_key = :k",
                    k=format_key)
    return (r.decimal_mark, r.date_order) if r else (None, None)


def save(s: TenantSession, format_key: str, *, decimal: Optional[str] = None,
         date_order: Optional[str] = None) -> None:
    """Keep a choice; what is not given stays as it was."""
    if (decimal is None and date_order is None) or not hasattr(s, "conn"):
        return
    execute(s, "insert into import_reading_choice as c (tenant_id, format_key, decimal_mark, date_order) "
               "values (:t, :k, :d, :o) on conflict (tenant_id, format_key) do update set "
               "decimal_mark = coalesce(excluded.decimal_mark, c.decimal_mark), "
               "date_order = coalesce(excluded.date_order, c.date_order), updated_at = now()",
            t=s.tenant_id, k=format_key, d=decimal, o=date_order)
