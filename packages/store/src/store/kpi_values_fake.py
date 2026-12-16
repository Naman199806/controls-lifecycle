"""In-memory stand-in for ``store.kpi_values`` (docs/org-contract.md), for the briefs that read KPIs (225, 226).

``FakeKpiValues().kpis_for(user_id)`` and ``.kpi_series(...)`` answer with the contract's ``KpiValue``. The seeded
sample has one line, its OEE for four weeks, and one KPI with no data. Pass your own ``values`` and ``owned``
({user_id: [(owner_kind, owner_id)]}) to shape it."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any, Optional

from .kpi_values import KpiValue

SAMPLE_LINE = "00000000-0000-4000-8000-000000000001"
SAMPLE_USER = "00000000-0000-4000-8000-0000000000aa"
SAMPLE_WEEK = date(2026, 12, 14)


def sample_values() -> list[KpiValue]:
    out = [KpiValue("oee", "line", SAMPLE_LINE, SAMPLE_WEEK - timedelta(weeks=3 - i), v, "live", 100.0, "",
                    owner_name="Line 1") for i, v in enumerate((61.2, 63.0, 62.4, 66.1))]
    out.append(KpiValue("schedule_attainment", "line", SAMPLE_LINE, SAMPLE_WEEK, None, "no_data", 0.0,
                        "Fed by a source not connected yet: a production schedule.", owner_name="Line 1"))
    return out


class FakeKpiValues:
    def __init__(self, values: Optional[Sequence[KpiValue]] = None,
                 owned: Optional[Mapping[Any, Sequence[tuple[str, str]]]] = None):
        self.values = list(sample_values() if values is None else values)
        owned = {SAMPLE_USER: [("line", SAMPLE_LINE)]} if owned is None else owned
        self.owned = {str(u): {(k, str(i)) for k, i in places} for u, places in owned.items()}

    def kpis_for(self, user_id: Any) -> list[KpiValue]:
        places = self.owned.get(str(user_id), set())
        newest: dict[tuple[str, str, str], KpiValue] = {}
        for v in sorted(self.values, key=lambda v: v.period_start):
            if (v.owner_kind, v.owner_id) in places:
                newest[v.kpi_key, v.owner_kind, v.owner_id] = v
        return list(newest.values())

    def kpi_series(self, kpi_key: str, owner_kind: str, owner_id: Any, weeks: int = 4) -> list[KpiValue]:
        got = sorted((v for v in self.values
                      if (v.kpi_key, v.owner_kind, v.owner_id) == (kpi_key, owner_kind, str(owner_id))),
                     key=lambda v: v.period_start)
        return got[-weeks:]
