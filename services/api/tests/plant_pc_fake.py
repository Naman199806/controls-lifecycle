"""An in-memory stand-in for store.collector_pc (brief 367): one row per tenant and site. Synthetic sample data."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

from store.collector_pc import PcRow


class FakePcStore:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], PcRow] = {}

    def lock(self, s, site, *, at):
        return self.rows.setdefault((s.tenant_id, site), PcRow(s.tenant_id, site, at, {}, {}))

    def save(self, s, site, *, reported_at, facts, problems):
        self.rows[(s.tenant_id, site)] = replace(self.rows[(s.tenant_id, site)], reported_at=reported_at,
                                                 facts=dict(facts), problems=dict(problems))

    def list_rows(self, s=None):
        return [r for (t, _), r in sorted(self.rows.items()) if s is None or t == s.tenant_id]

    def session(self, principal):
        from contextlib import nullcontext

        return nullcontext((self, SimpleNamespace(tenant_id=str(principal.tenant_id))))
