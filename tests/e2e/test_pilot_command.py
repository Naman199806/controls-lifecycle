"""E2E (brief 306): Racklore staff read one sample pilot over 4 weeks without asking the plant.

Real Postgres with every migration -> real store reads -> real rules -> the three routes. The sample records are the
ones packages/store/tests/test_pilot_command_db.py seeds: 30 days of baseline stops, four pilot weeks with longer
stops, a quiet technician, a missed review, stale data and one unanswered request. Skips without
STORE_TEST_DATABASE_URL. All data is synthetic; nothing leaves the process.
"""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT, ROOT / "tests" / "stack", ROOT / "services" / "api" / "tests", ROOT / "packages" / "store" / "tests"):
    sys.path.insert(0, str(extra))

from api.core.errors import install_error_handlers  # noqa: E402
from api.routes import pilot_command as routes  # noqa: E402
from store import make_engine, service_session  # noqa: E402
from test_pilot_command_db import NOW, seed  # noqa: E402
from v3_harness import principal  # noqa: E402


@pytest.fixture(scope="module")
def pilot_app():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from fresh_db import fresh_database
    from tests.load.localdb import migrate, sqlalchemy_url

    with fresh_database(url, "e2e_pilot_command") as fresh:
        migrate(fresh)
        engine = make_engine(sqlalchemy_url(fresh))
        with engine.begin() as conn:
            ids = seed(conn)

        @contextmanager
        def session():
            with service_session(engine) as s:
                yield s

        real = routes.admin_session
        routes.admin_session = session
        app = FastAPI()
        install_error_handlers(app)
        for route in routes.router.routes:
            for dep in route.dependant.dependencies:
                if dep.name == "principal":
                    app.dependency_overrides[dep.call] = lambda: principal(scopes=frozenset({"admin"}))
        app.dependency_overrides[routes.get_command_now] = lambda: NOW
        app.include_router(routes.router)
        try:
            yield TestClient(app), ids
        finally:
            routes.admin_session = real
            engine.dispose()


def test_the_page_says_how_the_pilot_is_doing(pilot_app):
    client, ids = pilot_app
    listed = client.get("/admin/pilot-command").json()["items"]
    assert [(i["line"], i["status"], i["decision"], i["week"]) for i in listed] == [("Filler line 3", "red", "no_go", 4)]

    r = client.get(f"/admin/pilot-command/{ids['plan']}")
    assert r.status_code == 200, r.text
    page = r.json()
    assert page["data"]["state"] == "stale" and page["data"]["guard_fires_7d"] == 1
    assert {(g["name"], g["people"], g["active"]) for g in page["adoption"]["roles"]} == {
        ("Engineers", 1, 1), ("Maintenance", 1, 0), ("Operators", 2, 1)}
    assert page["adoption"]["pilot_to_date"]["captures"] == 3 and page["adoption"]["reviews_held"] == 2
    assert page["value"]["baseline_locked"] and page["value"]["recovered_minutes"] < 0
    assert page["value"]["confidence"] == "low"               # one of four weeks is flagged: a planned stop
    assert page["support"]["requests_unanswered"] == 1 and page["support"]["urgent_tickets"] == 1
    found = [x["rule"] for x in page["risks"]]
    assert {"no_data", "no_weekly_review", "role_inactive", "kpi_worse"} <= set(found)
    # never a person, anywhere on the page
    for private in ("Sample Operator", "Sample Technician", str(ids["tech"]), str(ids["op1"])):
        assert private not in r.text


def test_the_weekly_note_is_a_draft_we_send(pilot_app):
    client, ids = pilot_app
    note = client.get(f"/admin/pilot-command/{ids['plan']}/note").json()
    assert note["sent_by_racklore"] is False
    assert "week 4 of 5" in note["subject"] and "Maintenance: 0 of 1 active" in note["text"]
    assert "Sample Technician" not in note["text"]
