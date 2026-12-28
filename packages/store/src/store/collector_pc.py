"""The plant PC's facts and open problems (brief 367): one row per tenant and site.

A tenant session (the collector's key, the plant's people, the worker) sees only its own tenant; a service session
(Racklore staff) sees every plant. Read-only toward plant systems.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping
from uuid import UUID

from ._sql import Session, execute, one_or_none, rows
from .session import TenantSession

MAX_ROWS = 2000
MAX_SITES = 200                      # per tenant: a collector that keeps renaming itself must not fill the table


@dataclass(frozen=True)
class PcRow:
    tenant_id: UUID
    site: str
    reported_at: datetime
    facts: dict[str, Any]
    problems: dict[str, Any]


def _row(r: Any) -> PcRow:
    return PcRow(r.tenant_id, r.site, r.reported_at, dict(r.facts), dict(r.problems))


def lock(s: TenantSession, site: str, *, at: datetime) -> PcRow | None:
    """The site's row, locked so two heartbeats cannot both send the same notice. Made empty if new; None when the
    tenant already has `MAX_SITES` other sites."""
    execute(s, "insert into collector_pc (tenant_id, site, reported_at) select :t, :s, :at "
               "where (select count(*) from collector_pc where tenant_id = :t) < :max "
               "on conflict (tenant_id, site) do nothing", t=s.tenant_id, s=site, at=at, max=MAX_SITES)
    r = one_or_none(s, "select * from collector_pc where tenant_id = :t and site = :s for update",
                    t=s.tenant_id, s=site)
    return _row(r) if r is not None else None


def save(s: TenantSession, site: str, *, reported_at: datetime, facts: Mapping[str, Any],
         problems: Mapping[str, Any]) -> None:
    execute(s, "update collector_pc set reported_at = :at, facts = cast(:f as jsonb), problems = cast(:p as jsonb) "
               "where tenant_id = :t and site = :s", t=s.tenant_id, s=site, at=reported_at,
            f=json.dumps(facts), p=json.dumps(problems))


def list_rows(s: Session) -> list[PcRow]:
    where, params = (" where tenant_id = :t", {"t": s.tenant_id}) if isinstance(s, TenantSession) else ("", {})
    return [_row(r) for r in rows(s, f"select * from collector_pc{where} order by tenant_id, site limit :n",
                                  n=MAX_ROWS, **params)]


__all__ = ["MAX_SITES", "PcRow", "list_rows", "lock", "save"]
