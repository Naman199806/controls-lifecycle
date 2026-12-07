import pytest

from api.main import app
from api.routes.risk import router as risk_router

if not any(getattr(r, "path", None) == "/risk/devices" for r in app.routes):
    app.include_router(risk_router)  # main.py wiring is an integration note


def _dev(name="ENET1", inhibited=False):
    return {"name": name, "catalog_number": "1756-ENBT", "series": "A",
            "raw_catalog_number": "1756-ENBT/A", "vendor": "Rockwell Automation",
            "firmware": "6.001", "parent": "Local", "slot": 2, "inhibited": inhibited}


def _post(client, headers, items):
    return client.post("/risk/devices", headers=headers, json={"items": items})


def test_requires_auth(client):
    assert _post(client, {}, [{"device": _dev()}]).status_code == 401


def test_scores_and_rollup(client, headers):
    r = _post(client, headers, [
        {"device": _dev("A"), "lifecycle_status": "active", "match": {"match_type": "exact", "qty_available": 2}},
        {"device": _dev("D"), "lifecycle_status": "discontinued", "criticality": 5},
    ])
    assert r.status_code == 200, r.text
    body = r.json()
    a, d = body["scores"]
    assert a["score"] == 0 and a["band"] == "low"
    assert d["score"] == 100 and d["band"] == "critical"
    assert all(s["weights_version"] == "risk-1.0.0" for s in body["scores"])
    m = body["machine"]
    assert m["max_score"] == 100 and m["counts"]["critical"] == 1 and m["counts"]["low"] == 1
    assert m["top_drivers"][0] == {"device_name": "D", "factor": "lifecycle", "points": 45,
                                   "reason": "lifecycle status is discontinued"}
    assert m["weights_version"] == "risk-1.0.0"


def test_factor_inputs_passed_through(client, headers):
    r = _post(client, headers, [{"device": _dev(inhibited=True), "lifecycle_status": "end_of_life",
                                 "match": {"match_type": "series_mismatch"},
                                 "downtime_cost_per_hour": 60000, "firmware_age_years": 11}])
    factors = {f["name"]: f["points"] for f in r.json()["scores"][0]["factors"]}
    assert factors == {"lifecycle": 30, "spares": 15, "firmware_age": 15, "downtime_cost": 10,
                       "criticality": 0, "inhibited": 0}


def test_deterministic(client, headers):
    items = [{"device": _dev(), "lifecycle_status": "end_of_life", "criticality": 4}]
    assert _post(client, headers, items).json() == _post(client, headers, items).json()


@pytest.mark.parametrize("item", [
    {"lifecycle_status": "obsolete-ish"},
    {"criticality": 6},
    {"criticality": 0},
    {"downtime_cost_per_hour": -1},
    {"firmware_age_years": -1},
    {"match": {"match_type": "maybe"}},
])
def test_rejects_bad_input(client, headers, item):
    assert _post(client, headers, [{"device": _dev(), **item}]).status_code == 422


def test_rejects_empty(client, headers):
    assert _post(client, headers, []).status_code == 422
