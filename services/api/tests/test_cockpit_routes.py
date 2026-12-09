"""Line owner cockpit routes (brief 123). Validation runs without a database; the flows run on a real Postgres
(all migrations, RLS) and skip without STORE_TEST_DATABASE_URL. Synthetic data only. No network, no LLM.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from cockpit_seed import NOW, make_people, migrated_engine, seed_line

from api.routes import cockpit as routes

READ = frozenset({"plant:read"})


# ---- without a database ------------------------------------------------------------------------------

def test_validation():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=READ)
    lid = uuid.uuid4()
    assert c.get("/lines/not-a-uuid/cockpit").status_code == 422
    assert c.get(f"/lines/{lid}/cockpit/digest", params={"base_url": "javascript:alert(1)"}).status_code == 422


def test_routes_are_read_only():
    methods = {m for r in routes.router.routes for m in r.methods}
    assert methods == {"GET"}


# ---- on a real database ------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def engine():
    eng = migrated_engine()
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def people(engine):
    return make_people(engine)


@pytest.fixture(scope="module")
def seeded(engine, people):
    return seed_line(engine, people)


@pytest.fixture
def client(engine, people, monkeypatch):
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_cockpit_now] = lambda: NOW

    def as_(name: str):
        t, u = people[name]
        who.current = principal(tenant=t, user=u, scopes=READ)
        return c
    return as_


def test_cockpit_lists_what_the_owner_does_today_in_order_with_reasons(client, seeded):
    r = client("owner").get(f"/lines/{seeded['line']}/cockpit")
    assert r.status_code == 200, r.text
    body = r.json()
    items = body["do_today"]["items"]
    assert [i["kind"] for i in items] == ["incident", "incident", "review_waiting", "obsolete_no_spare", "pm_due",
                                          "pm_due", "meeting_action"]
    assert [i["rank"] for i in items] == list(range(1, 8))
    assert [i["title"] for i in items][:3] == ["Filler stopped: E-101", "Capper cap jam", "E-101 guide"]
    assert "severity 1" in items[0]["why"] and "waiting for your review" in items[2]["why"]
    assert "discontinued" in items[3]["why"] and "no spare" in items[3]["why"]
    assert "ENBT" in items[3]["title"]
    assert "10 days overdue" in items[4]["why"] and "due today" in items[5]["why"] and "due tomorrow" in items[6]["why"]
    assert all(i["why"] and i["rule"] and i["href"].startswith("/") for i in items)
    assert body["do_today"]["total"] == 7 and body["do_today"]["hidden"] == 0
    assert body["line"] == f"Filler line {seeded['tag']}"


def test_health_strip_and_losses_in_minutes_and_dollars(client, seeded):
    body = client("owner").get(f"/lines/{seeded['line']}/cockpit").json()
    h = body["health"]
    assert h["has_data"] is True and h["week"]["oee"] is not None and h["state"] in ("green", "amber", "red")
    assert h["target"] == 0.85 and "10 points" in h["rule"]
    assert all(0 <= h["week"][k] <= 1 for k in ("oee", "availability", "performance", "quality"))
    rows = body["losses"]["rows"]
    assert [(r["label"], r["minutes"], r["dollars"]) for r in rows] == [("Jam", 270.0, 54000), ("Starved", 30.0, 6000)]
    assert rows[0]["machine_name"] == seeded["filler_name"] and rows[0]["machine_href"] == f"/machines/{seeded['filler']}"
    assert rows[0]["history_href"].endswith("/history")
    assert body["losses"]["cost_per_hour"] == 12000 and "budget" in body["losses"]["cost_source"]


def test_what_changed_and_projects_card_hidden_without_projects(client, seeded):
    body = client("owner").get(f"/lines/{seeded['line']}/cockpit").json()
    ch = body["changed"]
    assert ch["main"] == [] and ch["empty_main"] and ch["empty_plc"] and ch["empty_parameters"]
    assert "Upload a PLC project" in ch["empty_plc"]
    assert body["projects"] is None


def test_each_person_sees_their_own_reviews(client, seeded):
    eng = client("eng").get(f"/lines/{seeded['line']}/cockpit").json()
    assert "review_waiting" not in [i["kind"] for i in eng["do_today"]["items"]]
    tech = client("tech").get(f"/lines/{seeded['line']}/cockpit").json()
    assert "review_waiting" not in [i["kind"] for i in tech["do_today"]["items"]]


def test_digest_is_the_same_content_as_short_text_with_a_link(client, seeded):
    c = client("owner")
    d = c.get(f"/lines/{seeded['line']}/cockpit/digest", params={"base_url": "https://app.example"}).json()
    assert d["link"] == f"https://app.example/lines/{seeded['line']}"
    assert d["subject"].endswith("7 things to do today") and "OEE" in d["subject"]
    assert "1. Filler stopped: E-101." in d["text"] and "Jam: 270 min, $54,000" in d["text"]
    assert d["text"].rstrip().endswith(d["link"]) and len(d["text"].splitlines()) <= 20
    assert d == c.get(f"/lines/{seeded['line']}/cockpit/digest", params={"base_url": "https://app.example"}).json()


def test_empty_line_says_what_to_connect(client, engine, people):
    ids = seed_line(engine, people, full=False)
    body = client("owner").get(f"/lines/{ids['line']}/cockpit").json()
    assert body["health"]["state"] == "unknown" and body["health"]["has_data"] is False
    assert "Upload a MES" in body["health"]["empty"] and "Upload a MES" in body["losses"]["empty"]
    assert body["do_today"]["items"] == [] and "Nothing needs you today" in body["do_today"]["empty"]


def test_at_most_seven_items(client, engine, people):
    from store import incidents, tenant_session
    ids = seed_line(engine, people, full=False)
    t, u = people["owner"]
    with tenant_session(engine, t, u) as s:
        for n in range(10):
            incidents.create(s, incidents.IncidentIn(title=f"Stop {n}", machine_id=uuid.UUID(ids["filler"]), severity=2,
                                                     started_at=NOW - timedelta(hours=n + 1)))
    do = client("owner").get(f"/lines/{ids['line']}/cockpit").json()["do_today"]
    assert len(do["items"]) == 7 and do["total"] == 10 and do["hidden"] == 3


def test_another_company_gets_404_not_a_peek(client, seeded):
    c = client("other")
    assert c.get(f"/lines/{seeded['line']}/cockpit").status_code == 404
    assert c.get(f"/lines/{seeded['line']}/cockpit/digest").status_code == 404
    assert c.get(f"/lines/{uuid.uuid4()}/cockpit").status_code == 404
