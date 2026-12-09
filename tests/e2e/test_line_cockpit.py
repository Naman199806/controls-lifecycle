"""E2E (brief 123): a line owner opens the cockpit at shift start. The line has a week of MES counts and stops, two
open incidents, a change waiting for the owner, two PMs, a discontinued part with no spare and a meeting action.

The cockpit lists them in the right order, each with its reason; the losses are in minutes and dollars from the
line's downtime cost; the digest carries the same content with a link back. The owner then approves the change
through the real Line Hub routes and it leaves the list. Another company sees nothing.

Real Postgres via STORE_TEST_DATABASE_URL (skips otherwise). The routes are the real ``api.routes.cockpit`` and
``api.routes.line_hub`` on a local app (the lead registers them in api.main). Read-only toward the plant; no LLM.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
from cockpit_seed import NOW, make_people, migrated_engine, seed_line  # noqa: E402

READ_WRITE = frozenset({"plant:read", "plant:write"})


@pytest.fixture(scope="module")
def engine():
    eng = migrated_engine()
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    return make_people(engine)


@pytest.fixture
def api(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import cockpit, line_hub

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(cockpit.router, line_hub.router)
    c.app.dependency_overrides[cockpit.get_cockpit_now] = lambda: NOW
    c.app.dependency_overrides[line_hub.get_hub_today] = lambda: date(2026, 12, 8)

    def as_(name: str):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=READ_WRITE)
        return c
    return as_


def test_owner_opens_the_cockpit_and_it_says_what_to_do_today(api, engine, people):
    ids = seed_line(engine, people)
    c = api("owner")

    body = c.get(f"/lines/{ids['line']}/cockpit").json()
    do = body["do_today"]
    assert [(i["kind"], i["title"]) for i in do["items"]][:3] == [
        ("incident", "Filler stopped: E-101"), ("incident", "Capper cap jam"), ("review_waiting", "E-101 guide")]
    assert [i["kind"] for i in do["items"]][3:] == ["obsolete_no_spare", "pm_due", "pm_due", "meeting_action"]
    assert all(i["why"] and i["rule"] for i in do["items"])
    obsolete = do["items"][3]
    assert "1756-ENBT" in obsolete["title"] and obsolete["evidence"][0].startswith("device:")   # cited, not guessed

    health, losses = body["health"], body["losses"]
    assert health["state"] in ("green", "amber", "red") and health["week"]["oee"] is not None
    assert [(r["label"], r["minutes"], r["dollars"]) for r in losses["rows"]] == [("Jam", 270.0, 54000), ("Starved", 30.0, 6000)]
    assert losses["rows"][0]["machine_href"] == f"/machines/{ids['filler']}"

    digest = c.get(f"/lines/{ids['line']}/cockpit/digest", params={"base_url": "https://app.example"}).json()
    assert f"Filler line {ids['tag']}" in digest["subject"] and digest["link"].endswith(f"/lines/{ids['line']}")
    assert "Filler stopped: E-101" in digest["text"] and "$54,000" in digest["text"]

    # the owner approves the waiting change through Line Hub: it leaves the list, everything else stays
    r = c.post(f"/change-requests/{ids['cr']}/reviews", json={"decision": "approve", "comment": "Looks right"})
    assert r.status_code == 200, r.text
    kinds = [i["kind"] for i in c.get(f"/lines/{ids['line']}/cockpit").json()["do_today"]["items"]]
    assert "review_waiting" not in kinds and len(kinds) == 6

    # nothing leaks to another company
    assert api("other").get(f"/lines/{ids['line']}/cockpit").status_code == 404
    assert api("other").get(f"/lines/{ids['line']}/cockpit/digest").status_code == 404
