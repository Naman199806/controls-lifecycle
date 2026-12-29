"""E2E (brief 358): a short number says so, on a real Postgres with RLS.

A collector reports a stretch it could not read. The KPI page, both handovers, the weekly review and the cockpit say
so, the signed ones keep it, and another company sees nothing of it. A node waited for reaches the connect page, and a
misspelt machine in a stop log waits for a person. Synthetic sample data only.

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_zz_short_numbers.py
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")

SCOPES = frozenset({"plant:read", "plant:write", "ingest:write"})


@pytest.fixture(scope="module")
def engine():
    from v1_support import migrated_engine

    eng = migrated_engine()
    yield eng
    eng.dispose()


class Company:
    def __init__(self, engine):
        from v1_support import make_tenant, seed_plant
        from v3_harness import make_client, principal

        from api.routes import cockpit, connections, handover, kpis, known_names, shifts, weekly_review

        tenant, user = make_tenant(engine, f"Sample Juice {uuid.uuid4().hex[:6]}")
        _, line, filler = seed_plant(engine, tenant, machine="Filler")
        self.line, self.filler = str(line), str(filler)
        self.client, who = make_client(*(m.router for m in (connections, handover, shifts, weekly_review, cockpit, kpis,
                                                            known_names)))
        who.current = principal(tenant=tenant, user=user, scopes=SCOPES)

    def ok(self, method, path, status=(200, 201), **kw):
        r = self.client.request(method, path, **kw)
        assert r.status_code in status, f"{method} {path}: {r.status_code} {r.text}"
        return r.json()


@pytest.fixture
def companies(engine, monkeypatch):
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    return Company(engine), Company(engine)


def read_by(c: Company) -> str:
    cid = c.ok("POST", "/connections", json={"line_id": c.line, "kind": "opcua", "endpoint_label": "Line PLC"})["id"]
    c.ok("PUT", f"/connections/{cid}/map", json={"items": [{"address": "F", "machine_id": c.filler,
                                                            "role": "run_state", "params": {}}]})
    c.ok("POST", f"/connections/{cid}/status", json={"on": True})
    return cid


def test_every_page_says_what_was_not_read_and_only_to_its_company(companies):
    a, b = companies
    now = datetime.now(timezone.utc)
    lost = (now - timedelta(minutes=50), now - timedelta(minutes=20))
    window = {"shift_name": "Sample shift", "start_at": (now - timedelta(hours=3)).isoformat(), "end_at": now.isoformat()}

    def pages(c: Company) -> dict:
        return {                                                            # the week the gap began in: near Monday 0:00 UTC it is last week
            "kpis": c.ok("GET", f"/lines/{c.line}/kpis", params={"days": 7}).get("gaps") or None,
            "handover": c.ok("POST", f"/lines/{c.line}/handovers", json=window)["not_read"],
            "weekly": c.ok("GET", f"/lines/{c.line}/weekly-review",
                           params={"week": lost[0].date().isoformat()})["report"].get("not_read"),
            "cockpit": c.ok("GET", f"/lines/{c.line}/cockpit")["not_read"],
            "shift": c.ok("POST", f"/lines/{c.line}/shift-reports", json={"shift": "current"})["not_read"],
        }

    # the running shift began four hours ago: with the default shifts, a run just after 6:00, 14:00 or 22:00 UTC asked the
    # new shift about a gap of the one before
    turn = [(now + timedelta(hours=h)).strftime("%H:%M") for h in (-4, 8)]
    for c in (a, b):
        c.ok("PUT", f"/lines/{c.line}/shift-calendar", json={"tz": "UTC", "shifts": [
            {"name": "Sample shift 1", "start": turn[0], "end": turn[1]}, {"name": "Sample shift 2", "start": turn[1], "end": turn[0]}]})

    cid = read_by(a)
    read_by(b)
    assert not any(pages(a).values())                                       # nothing missing: nothing is shown
    a.ok("POST", f"/connections/{cid}/collector/gaps", json={"items": [
        {"start": lost[0].isoformat(), "end": lost[1].isoformat(), "reason": "the link dropped"}]})
    said = pages(a)
    assert all(said.values()), said
    assert all(said[k]["machines"] == ["Filler"] for k in ("handover", "weekly", "cockpit", "shift")), said
    assert not any(pages(b).values())

    report = a.ok("POST", f"/lines/{a.line}/shift-reports", json={"shift": "current"})
    a.ok("PATCH", f"/shift-reports/{report['id']}", json={"safety_events": 0})
    signed = a.ok("POST", f"/shift-reports/{report['id']}/sign", json={"name": "Sample Ana"})
    a.ok("POST", f"/connections/{cid}/status", json={"on": False})          # the source is taken away
    kept = a.ok("GET", f"/shift-reports/{report['id']}")
    assert kept["not_read"] == signed["not_read"] and "was not read" in kept["summary_text"]
    assert b.client.get(f"/shift-reports/{report['id']}").status_code == 404


def test_a_node_waited_for_reaches_the_connect_page(companies):
    a, b = companies
    cid = a.ok("POST", "/connections", json={"line_id": a.line, "kind": "mqtt", "endpoint_label": "Edge"})["id"]
    a.ok("POST", f"/connections/{cid}/collector/health", json={"status": "up", "waiting_nodes": ["sample/node-1/io"]})
    assert a.ok("GET", f"/connections/{cid}")["health"]["waiting_nodes"] == ["sample/node-1/io"]
    a.ok("POST", f"/connections/{cid}/collector/health", json={"status": "up"})
    assert not a.ok("GET", f"/connections/{cid}")["health"].get("waiting_nodes")
    assert b.client.get(f"/connections/{cid}").status_code == 404


def test_a_misspelt_machine_waits_for_a_person(companies):
    a, b = companies
    line = "Line 1"                                                         # what seed_plant calls it
    csv = f"Start,End,Machine,Line,Reason\n2026-12-01 06:00,2026-12-01 06:10,Filer,{line},Jam\n"

    def bring(c: Company) -> dict:
        return c.ok("POST", "/kpis/import", files={"file": ("sample_stops.csv", csv.encode(), "text/csv")},
                    data={"kind": "downtime"})

    got = bring(a)
    assert got["matched_rows"] == 0 and got["waiting_rows"] == 1
    [asked] = a.ok("POST", "/known-names/check", json={"kind": "machine", "names": ["Filer"]})["items"]
    assert asked["status"] == "none" and asked["closest"][0]["name"] == "Filler"
    a.ok("POST", "/known-names", json={"kind": "machine", "name": "Filer", "target_id": a.filler, "same": True})
    again = bring(a)
    assert again["matched_rows"] == 1 and again["waiting_rows"] == 0
    assert bring(b)["waiting_rows"] == 1                                    # the answer is one company's own
