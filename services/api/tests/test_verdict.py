import pytest
from rules import load_rules

from api.main import app
from api.routes.verdict import get_rules_dep


@pytest.fixture
def seeded():
    app.dependency_overrides[get_rules_dep] = lambda: load_rules(include_synthetic=True)
    yield
    app.dependency_overrides.pop(get_rules_dep, None)


def _installed(catalog="1756-ENBT", series="A", firmware="6.001", keying="Disabled"):
    return {"name": "ENET1", "catalog_number": catalog, "series": series,
            "raw_catalog_number": f"{catalog}/{series}", "vendor": "Rockwell Automation",
            "firmware": firmware, "parent": "Local", "slot": 2, "keying": keying}


def _post(client, headers, body):
    return client.post("/verdict", headers=headers, json=body)


def test_verdict_compatible(client, headers, seeded):
    r = _post(client, headers, {"installed": _installed(), "candidate": {"catalog_number": "1756-ENBT/B"},
                              "context": {"controller_firmware": "20.011"}})
    assert r.status_code == 200
    j = r.json()
    assert j["result"] == "compatible"
    assert {"ra-1756-enbt-a-to-b", "ra-keying-disabled"} <= set(j["rule_ids"])
    assert j["citations"] and j["reasons"]


def test_verdict_not_compatible(client, headers, seeded):
    body = {"installed": _installed("1756-EN2T", "C", "5.028", "Disabled"),
            "candidate": {"catalog_number": "1756-EN2T/D", "firmware": "11.0"},
            "context": {"controller_firmware": "17.004"}}
    j = _post(client, headers, body).json()
    assert j["result"] == "not_compatible"
    assert "ra-1756-en2t-fw-req" in j["rule_ids"]
    assert j["citations"]


def test_verdict_needs_review_by_default(client, headers, seeded):
    body = {"installed": _installed("9999-XYZ", "A", "1.0", None), "candidate": {"catalog_number": "9999-XYZ/B"}}
    j = _post(client, headers, body).json()
    assert j["result"] == "needs_review"
    assert j["rule_ids"] == [] and j["citations"] == []


def test_verdict_context_changes_outcome(client, headers, seeded):
    inst = _installed("1756-ENBT", "A", "6.001", "Disabled")
    cand = {"catalog_number": "1756-EN2T/D"}
    assert _post(client, headers, {"installed": inst, "candidate": cand}).json()["result"] == "needs_review"
    ok = _post(client, headers, {"installed": inst, "candidate": cand,
                                 "context": {"controller_firmware": "20.011"}}).json()
    assert ok["result"] == "compatible"


def test_verdict_requires_auth(client):
    assert _post(client, {}, {"installed": _installed(), "candidate": {"catalog_number": "x"}}).status_code == 401


def test_verdict_rejects_unknown_candidate_field(client, headers):
    body = {"installed": _installed(), "candidate": {"catalog_number": "1756-ENBT/B", "bogus": 1}}
    assert _post(client, headers, body).status_code == 422


def test_verdict_production_rules_exclude_synthetic(client, headers):
    # No override: default_rules() skips synthetic seed data, so nothing is claimed safe.
    r = _post(client, headers, {"installed": _installed(), "candidate": {"catalog_number": "1756-ENBT/B"}})
    assert r.json()["result"] == "needs_review" and r.json()["citations"] == []
