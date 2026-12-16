"""GET /me/summary (brief 232): the overview aggregation per department, on a fake source (no database)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace as NS

import pytest

from api.routes import me as routes

TODAY = date(2026, 12, 16)
NOW = datetime(2026, 12, 16, 9, tzinfo=timezone.utc)
DEPARTMENTS = ["plant_leadership", "production", "maintenance", "quality", "controls", "process_engineering",
               "continuous_improvement", "npi"]


def _kpi(key, value, status="live", owner="l1"):
    return NS(kpi_key=key, owner_kind="line", owner_id=owner, value=value, status=status, feed_hint="Connect data")


class Fake:
    def __init__(self, key, **over):
        self.data = dict(
            department=key, stops=4, tickets=2, pms=1, rounds=3, approvals=2, goals_to_answer=1,
            kpis=[_kpi("scrap_pct", 2.0), _kpi("oee", 0.61), _kpi("mttr", None, "no_data"), _kpi("mtbf", 40),
                  _kpi("first_pass_yield", 97), _kpi("oee", 0.9, owner="l2")],
            goals=[NS(kpi_key="oee", owner_id="l1", target=0.7, status="at_risk", title="Lift OEE"),
                   NS(kpi_key=None, owner_id="u1", target=1, status="on_track", title="Development: lead a kaizen")],
            wins=[{"title": f"Win {i}", "href": f"/projects/{i}", "on": date(2026, 10, i), "minutes_per_month": 10.0}
                  for i in (2, 9, 5, 7)],
            one_on_one={"manager": "Morgan", "notes": "Talk about PMs", "last_met_at": NOW},
            setup=[{"key": "numbers", "label": "See your numbers"}],
            skills=[{"title": "Capper changeover", "line": "Filler", "on": date(2026, 9, 1)}])
        self.data.update(over)

    def __getattr__(self, name):
        if name in self.__dict__.get("data", {}):
            return lambda *a: self.data[name]
        raise AttributeError(name)


FIRST = {"plant_leadership": "approvals", "production": "stops", "maintenance": "tickets", "quality": "tickets",
         "controls": "approvals", "process_engineering": "approvals", "continuous_improvement": "tickets",
         "npi": "tickets"}


@pytest.mark.parametrize("dept", DEPARTMENTS)
def test_overview_per_department(dept):
    out = routes.build_summary(Fake(dept), TODAY)
    today = {r["key"]: r["count"] for r in out["today"]}
    assert today == {"stops": 4, "tickets": 2, "pm": 1, "rounds": 3, "approvals": 2, "goals": 1}
    assert out["today"][0]["key"] == FIRST[dept]
    assert len(out["kpis"]) == 4 and out["kpis"][0]["key"] == "oee"          # the one with a goal comes first
    assert out["kpis"][0]["target"] == 0.7 and out["kpis"][0]["value"] == 0.61
    assert [w["title"] for w in out["wins"]["items"]] == ["Win 9", "Win 7", "Win 5"]
    assert out["one_on_one"]["manager"] == "Morgan"
    assert out["setup"] == [{"key": "numbers", "label": "See your numbers"}]
    assert out["development_goals"] == [{"title": "Development: lead a kaizen", "status": "on_track"}]
    assert out["skills"][0]["title"] == "Capper changeover"


def test_switch_off_says_so_and_no_data_stays_no_data():
    out = routes.build_summary(Fake("production", wins=None, one_on_one=None, skills=None, goals=[],
                                    kpis=[_kpi("oee", None, "no_data")]), TODAY)
    assert out["wins"] == {"off": True, "items": []}
    assert out["one_on_one"] is None and out["skills"] is None
    assert out["kpis"][0]["value"] is None and out["kpis"][0]["status"] == "no_data" and out["kpis"][0]["target"] is None


def test_unknown_department_still_lists_everything():
    out = routes.build_summary(Fake(None), TODAY)
    assert [r["key"] for r in out["today"]][0] == "stops" and len(out["today"]) == 6


def test_pm_due_and_round_due_rules():
    task = lambda days, done: NS(interval_days=days, last_done_at=done)  # noqa: E731
    at = lambda d: datetime(2026, 12, d, 8, tzinfo=timezone.utc)  # noqa: E731
    assert routes.pm_due(task(7, at(9)), TODAY) and routes.pm_due(task(7, None), TODAY)
    assert not routes.pm_due(task(7, at(10)), TODAY) and not routes.pm_due(task(None, None), TODAY)
    period = lambda a, b, f=None: {"start": at(a), "late_until": at(b), "finished_at": f}  # noqa: E731
    assert routes.round_due({"periods": [period(16, 17)]}, NOW)
    assert not routes.round_due({"periods": [period(16, 17, at(16)), period(17, 18)]}, NOW)
    assert not routes.round_due({"periods": []}, NOW)


def test_only_signed_in_people():
    from v3_harness import make_client

    from api.core.auth import Principal

    client, who = make_client(routes.router)
    who.current = Principal(kind="api_key", user_id=None, tenant_id="t", scopes=frozenset({"plant:read"}))
    assert client.get("/me/summary").status_code == 403
