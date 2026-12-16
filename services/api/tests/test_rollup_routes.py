"""Brief 219 routes: who may see which plant and the company view. The database is faked; the rules are real."""
from __future__ import annotations

from dataclasses import replace

import pytest
from v3_harness import make_client, principal

from api.routes import rollup as routes
from test_rollup_rules import line

P1, P2 = "00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002"


class Fake:
    def __init__(self, **who):
        self.who = {"is_admin": False, "is_operations": False, "role": None, "team_plants": set(),
                    "plants": [(P1, "Akron"), (P2, "Toledo")], **who}

    def access(self, principal):
        return self.who

    def facts(self, principal, plant_ids, now):
        lines = (line("good", P1, oee=0.8), line("bad", P1, oee=0.1, reasons=["gap"]))
        return [replace(f, plant_name="Akron") for f in lines if f.plant_id in plant_ids], False


@pytest.fixture
def get(monkeypatch):
    def _get(path, **who):
        monkeypatch.setattr(routes, "_source", lambda: Fake(**who))
        client, current = make_client(routes.router)
        current.current = principal()
        return client.get(path)
    return _get


def test_manager_sees_only_their_plant(get):
    me = {"role": "manager", "team_plants": {P1}}
    ok = get(f"/plants/{P1}/overview", **me)
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["totals"]["oee"] == 0.8 and body["totals"]["excluded"][0]["name"] == "bad"
    assert [x["status"] for x in body["lines"]] == ["trusted", "not_yet_trusted"]
    assert get(f"/plants/{P2}/overview", **me).status_code == 403
    assert get("/company/overview", **me).status_code == 403
    assert get("/plants/00000000-0000-0000-0000-0000000000ff/overview", **me).status_code == 404


def test_operations_sees_the_company_and_untrusted_plants_are_named(get):
    got = get("/company/overview", is_operations=True)
    assert got.status_code == 200, got.text
    body = got.json()
    assert [p["plant_name"] for p in body["plants"]] == ["Akron", "Toledo"]
    assert {p["plant_name"] for p in body["excluded_plants"]} == {"Akron", "Toledo"}     # a gap; no lines
    assert body["totals"]["oee"] is None


def test_other_roles_are_refused(get):
    assert get(f"/plants/{P1}/overview", role="maintenance", team_plants={P1}).status_code == 403
