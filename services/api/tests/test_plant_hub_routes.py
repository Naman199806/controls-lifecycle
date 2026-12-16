"""Brief 234 route: the drill paths both ways and who may open whom. The database is faked; the org is the contract fake."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace

import pytest
from store.org_fake import PLANT_AKRON, PLANT_DAYTON, FakeOrg
from v3_harness import make_client, principal

from api.routes import plant_hub as routes

PLANTS = [{"id": PLANT_AKRON, "name": "Akron"}, {"id": PLANT_DAYTON, "name": "Dayton"}]
PLACES = {
    "plants": PLANTS,
    "lines": [{"id": "line-a1", "name": "Filler line 1", "plant_id": PLANT_AKRON},
              {"id": "line-a3", "name": "Machining", "plant_id": PLANT_AKRON},
              {"id": "line-d1", "name": "Extruder 1", "plant_id": PLANT_DAYTON}],
    "machines": [{"id": "machine-a1-filler", "name": "Filler", "line_id": "line-a1"}],
    "teams": [{"id": "team-a", "name": "Day shift", "plant_id": PLANT_AKRON}],
}
COST = SimpleNamespace(kpi_key="cost_of_downtime", period_start=date(2026, 12, 7), value=1800.0, status="live",
                       feed_hint="")


class Source:
    org = FakeOrg()

    def places(self):
        return PLACES

    def values(self, plant_id):
        return [COST] if plant_id == PLANT_AKRON else []


@pytest.fixture
def get(monkeypatch):
    @contextmanager
    def source(p):
        yield Source()

    monkeypatch.setattr(routes, "_source", source)
    client, current = make_client(routes.router)

    def _get(who, path="/plant-hub"):
        current.current = principal(user=who)
        return client.get(path)

    return _get


def test_lines_show_owner_and_department_and_departments_show_their_lines(get):
    out = get("u-dana.ortiz").json()
    a1 = next(x for x in out["lines"] if x["line_id"] == "line-a1")
    assert [(o["name"], o["department_key"]) for o in a1["owners"]] == [("Taylor Moss", "production")]
    assert a1["machines"] == [{"id": "machine-a1-filler", "name": "Filler"}]
    production = next(d for d in out["departments"] if d["key"] == "production")
    assert production["line_ids"] == ["line-a1", "line-d1"]           # the same link, from the other end
    assert len(out["departments"]) == 8
    assert next(x for x in out["lines"] if x["line_id"] == "line-a3")["owners"] == []


@pytest.mark.parametrize("viewer,may_open", [
    ("u-dana.ortiz", True),       # admin
    ("u-sam.reyes", True),        # plant leadership above the owner
    ("u-sup.filler", True),       # the owner
    ("u-maint.akron", False),     # a peer's chain
    ("u-op.one", False),          # below the owner
])
def test_who_may_open_the_owner_per_role(get, viewer, may_open):
    a1 = next(x for x in get(viewer).json()["lines"] if x["line_id"] == "line-a1")
    assert a1["owners"][0]["can_open"] is may_open


def test_one_plant_kpis_goal_owners_and_current_plant():
    out = routes.assemble(Source.org, PLACES, {PLANT_AKRON: [COST]}, "u-sam.reyes", PLANT_AKRON)
    assert out["current_plant_id"] == PLANT_AKRON
    assert [x["line_id"] for x in out["lines"]] == ["line-a1", "line-a3"]
    assert out["kpis"] == [{"plant_id": PLANT_AKRON, "kpi_key": "cost_of_downtime", "name": "Cost of downtime",
                            "unit": "cost", "period_start": date(2026, 12, 7), "value": 1800.0, "status": "live",
                            "feed_hint": ""}]
    ids = set(out["goal_owner_ids"])
    assert {PLANT_AKRON, "team-a", "u-sup.filler"} <= ids and "u-sup.extr" not in ids
    assert routes.assemble(Source.org, PLACES, {}, "u-sup.extr")["current_plant_id"] == PLANT_DAYTON


def test_unknown_plant_is_not_found(get):
    assert get("u-dana.ortiz", "/plant-hub?plant_id=00000000-0000-0000-0000-000000000001").status_code == 404
