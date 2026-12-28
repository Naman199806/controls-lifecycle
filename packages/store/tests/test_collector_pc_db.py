"""Brief 367: the plant PC table. One row per site, tenants apart. Synthetic sample rows."""
from __future__ import annotations

from datetime import datetime, timezone

import store
from store import collector_pc

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _save(session, site, problems):
    with session() as s:
        assert collector_pc.lock(s, site, at=NOW) is not None
        collector_pc.save(s, site, reported_at=NOW, facts={"disk_free_bytes": 1}, problems=problems)


def test_one_row_per_site_and_tenants_stay_apart(a, b, svc):
    assert store.collector_pc is collector_pc
    _save(a, "Sample PC A", {"disk": {"code": "disk_low"}})
    _save(a, "Sample PC A", {})
    _save(b, "Sample PC B", {})
    with a() as s:
        mine = [r for r in collector_pc.list_rows(s) if r.site.startswith("Sample PC")]
        assert [(r.site, r.problems, r.facts) for r in mine] == [("Sample PC A", {}, {"disk_free_bytes": 1})]
    with b() as s:
        assert "Sample PC A" not in {r.site for r in collector_pc.list_rows(s)}
    with svc() as s:
        assert {"Sample PC A", "Sample PC B"} <= {r.site for r in collector_pc.list_rows(s)}


def test_a_tenant_cannot_grow_the_table_without_end(a, monkeypatch):
    monkeypatch.setattr(collector_pc, "MAX_SITES", 0)
    with a() as s:
        assert collector_pc.lock(s, "Sample one too many", at=NOW) is None
