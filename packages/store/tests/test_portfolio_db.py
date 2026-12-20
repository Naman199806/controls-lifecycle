"""store.portfolio reads on a real Postgres (brief 301): three SAMPLE plants, critical work, freshness, definition stamps, RLS."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from store import lines, plants, portfolio, tickets


def _run(s, line_id, ended):
    s.conn.execute(text(
        "insert into production_run (id, tenant_id, line_id, natural_key, shift, started_at, ended_at, good_count, "
        "scrap_count, ideal_cycle_seconds, source_row, match_method) values (:id, :t, :l, :k, 'A', :a, :b, 10, 0, 1, 1, "
        "'exact')"), {"id": uuid.uuid4(), "t": s.tenant_id, "l": line_id, "k": uuid.uuid4().hex,
                      "a": ended - timedelta(hours=1), "b": ended})


def test_three_sample_plants_reads_and_isolation(a, b):
    now = datetime.now(timezone.utc)
    with a() as s:
        made = []
        for name in ("Akron", "Dayton", "Toledo"):
            p = plants.create(s, f"{name} {uuid.uuid4().hex[:6]}")
            made.append((p, lines.create(s, p.id, f"{name} line")))
        (p1, l1), (p2, l2), (p3, l3) = made
        me = (s.user_id, "A")
        tickets.create(s, p1.id, title="urgent open", by=me, owner=me, line_id=l1.id, priority="urgent")
        tickets.create(s, p1.id, title="urgent two", by=me, owner=me, line_id=l1.id, priority="urgent")
        tickets.create(s, p1.id, title="normal", by=me, owner=me, line_id=l1.id)
        tickets.create(s, p1.id, title="secret urgent", by=me, owner=me, line_id=l1.id, priority="urgent", restricted=True)
        tickets.create(s, p2.id, title="urgent elsewhere", by=me, owner=me, line_id=l2.id, priority="urgent")
        ids = [l1.id, l2.id, l3.id]
        assert portfolio.critical_open(s, ids) == {str(l1.id): 2, str(l2.id): 1}
        assert portfolio.critical_open(s, []) == {}

        _run(s, l1.id, now - timedelta(hours=2))
        _run(s, l2.id, now - timedelta(days=6))
        got = portfolio.last_data(s, ids)
        assert abs((got[str(l1.id)] - (now - timedelta(hours=2))).total_seconds()) < 5
        assert portfolio.freshness(got[str(l1.id)], now) == "fresh" and portfolio.freshness(got[str(l2.id)], now) == "stale"
        assert str(l3.id) not in got and portfolio.freshness(None, now) == "none"

        s.conn.execute(text(
            "insert into kpi_value (tenant_id, kpi_key, owner_kind, owner_id, plant_id, grain, period_start, value, status, "
            "coverage_pct, parts) values (:t, 'oee', 'line', :l, :p, 'week', '2026-12-07', 0.7, 'live', 100, "
            "cast(:parts as jsonb))"), {"t": s.tenant_id, "l": l2.id, "p": p2.id, "parts": '{"definition_id": "kpi-library-old"}'})
        assert portfolio.definitions(s, ids) == {str(l2.id): "kpi-library-old"}
    with b() as s:                                                  # another company sees none of it
        assert portfolio.critical_open(s, ids) == {} and portfolio.last_data(s, ids) == {}
        assert portfolio.definitions(s, ids) == {}
