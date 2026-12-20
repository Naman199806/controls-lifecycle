"""Live facts for the IT self-check page (brief 276). Read-only catalog and own-tenant counts; no content."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ._sql import one_or_none, rows
from .session import ServiceSession, TenantSession


@dataclass(frozen=True)
class RlsCoverage:
    tenant_tables: int
    with_rls: int
    missing: tuple[str, ...]


@dataclass(frozen=True)
class AuditFacts:
    append_only: bool                 # the trigger that blocks UPDATE/DELETE on audit_log exists
    entries_30d: int
    newest: datetime | None


@dataclass(frozen=True)
class CollectorFacts:
    connections: int
    live: int                         # connections seen in the last 24 h
    newest_seen: datetime | None


def rls_coverage(s: ServiceSession) -> RlsCoverage:
    """Every public table that carries a ``tenant_id`` column must have row-level security on."""
    got = rows(s, "select c.relname, c.relrowsecurity from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                  "where n.nspname = 'public' and c.relkind in ('r', 'p') and exists (select 1 from pg_attribute a "
                  "where a.attrelid = c.oid and a.attname = 'tenant_id' and not a.attisdropped) order by c.relname")
    missing = tuple(r.relname for r in got if not r.relrowsecurity)
    return RlsCoverage(len(got), len(got) - len(missing), missing)


def audit_facts(s: TenantSession) -> AuditFacts:
    trig = one_or_none(s, "select exists (select 1 from pg_trigger where tgrelid = 'public.audit_log'::regclass "
                          "and tgname = 'audit_log_append_only' and not tgisinternal) as ok")
    r = one_or_none(s, "select count(*) filter (where at > now() - interval '30 days') as n, max(at) as newest "
                       "from audit_log")
    return AuditFacts(bool(trig.ok), int(r.n or 0), r.newest)


def collector_facts(s: TenantSession) -> CollectorFacts:
    r = one_or_none(s, "select count(*) as n, count(*) filter (where last_seen > now() - interval '24 hours') as live, "
                       "max(last_seen) as newest from connection")
    return CollectorFacts(int(r.n or 0), int(r.live or 0), r.newest)


__all__ = ["AuditFacts", "CollectorFacts", "RlsCoverage", "audit_facts", "collector_facts", "rls_coverage"]
