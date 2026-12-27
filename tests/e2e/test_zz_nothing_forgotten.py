"""E2E (brief 359): nothing forgotten at shift change, over several shifts, on a real Postgres with RLS.

A fix is saved as temporary from the machine card (and one with nothing said). It stays on every handover until a person
closes it with a name and a reason; open items say how long they have been carried by the line's own shift calendar;
safety is answered by a person; the lead picks at most three things; a signed handover keeps what it was signed with;
the weekly review lists what has waited too long; another company sees none of it. Synthetic sample data only.

Run: STORE_TEST_DATABASE_URL=postgresql://... pytest tests/e2e/test_zz_nothing_forgotten.py
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
pytestmark = pytest.mark.skipif(not os.environ.get("STORE_TEST_DATABASE_URL"), reason="needs STORE_TEST_DATABASE_URL")

SCOPES = frozenset({"plant:read", "plant:write"})
CALENDAR = {"tz": "UTC", "shifts": [{"name": "Early", "start": "06:00", "end": "14:00"},
                                    {"name": "Late", "start": "14:00", "end": "22:00"},
                                    {"name": "Night", "start": "22:00", "end": "06:00"}]}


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

        from api.routes import carry, handover, incidents, machine_help, shifts

        self.tenant, user = make_tenant(engine, f"Sample Juice {uuid.uuid4().hex[:6]}")
        _, line, filler = seed_plant(engine, self.tenant, machine="Filler")
        self.engine, self.line, self.filler = engine, str(line), str(filler)
        self.client, who = make_client(*(m.router for m in (carry, handover, incidents, machine_help, shifts)))
        who.current = principal(tenant=self.tenant, user=user, scopes=SCOPES)

    def ok(self, method, path, status=(200, 201), **kw):
        r = self.client.request(method, path, **kw)
        assert r.status_code in status, f"{method} {path}: {r.status_code} {r.text}"
        return r.json()

    def sql(self, statement, **params):
        with self.engine.begin() as conn:
            conn.execute(text(statement), {"t": self.tenant, **params})

    def fix(self, what, lasting=None):
        body = {"client_id": uuid.uuid4().hex, "your_name": "Sample Sam", "cause": "Worn part", "fix_text": what}
        if lasting:
            body["lasting"] = lasting
        return self.ok("POST", f"/machines/{self.filler}/fix", json=body)["ticket_id"]

    def draft(self, hours_back=0.0):
        end = datetime.now(timezone.utc) - timedelta(hours=hours_back)
        return self.ok("POST", f"/lines/{self.line}/handovers",
                       json={"shift_name": "Sample", "start_at": (end - timedelta(hours=8)).isoformat(),
                             "end_at": end.isoformat()})["id"]

    def carry(self, hid, kind="handover"):
        return self.ok("GET", f"/handover-carry/{kind}/{hid}")


@pytest.fixture
def companies(engine, monkeypatch):
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    return Company(engine), Company(engine)


def test_a_temporary_repair_stays_until_a_person_closes_it(companies):
    a, b = companies
    a.ok("PUT", f"/lines/{a.line}/shift-calendar", json=CALENDAR)
    opened = datetime.now(timezone.utc) - timedelta(hours=52)
    a.ok("POST", "/incidents", json={"title": "Guard switch bridged", "machine_id": a.filler, "severity": 2,
                                     "started_at": opened.isoformat()})
    temporary = a.fix("Cable tie holds the sensor", "temporary")
    unsaid = a.fix("Reset the drive")
    assert a.ok("GET", f"/repairs/ticket/{unsaid}") == {"answer": None, "repair": None}

    first = a.draft()
    got = a.carry(first)
    [held] = got["temporary"]
    assert held["text"] == "Cable tie holds the sensor" and held["machine_name"] == "Filler" and held["repair_id"]
    [incident] = [i for i in got["open"] if i["kind"] == "incident"]
    assert incident["carried"]["unit"] == "shifts" and incident["carried"]["count"] >= 6
    assert incident["carried"]["text"].startswith(f"open for {incident['carried']['count']} shifts, since ")
    assert got["safety"]["answered"] is False and [i["text"] for i in got["safety"]["items"]] == ["Guard switch bridged"]
    assert {f["text"]: f["answer"] for f in got["repairs"]} == {"Cable tie holds the sensor": "temporary",
                                                                "Reset the drive": None}
    assert "lasting or temporary: not said" in got["text"] and "Fixed" not in got["text"]
    assert got["suggestions"][0] == {"ref": incident["ref"], "why": "safety"}

    # Safety is a person's choice, and the lead picks at most three, each with a name.
    assert a.client.post(f"/handovers/{first}/sign", json={"name": "Sample Ana"}).status_code == 422
    url = f"/handover-carry/handover/{first}"
    pick = {"ref": incident["ref"], "who": "Sample Raj"}
    assert a.client.put(url, json={"picks": [pick] * 4}).status_code == 422
    assert a.client.put(url, json={"picks": [{**pick, "who": "  "}]}).status_code == 422
    said = a.ok("PUT", url, json={"safety": {"none": True}, "picks": [pick], "your_name": "Sample Ana"})
    assert said["safety"]["answered"] and said["safety"]["none"] and said["picks"][0]["who"] == "Sample Raj"
    a.ok("POST", f"/handovers/{first}/sign", json={"name": "Sample Ana"})
    signed = a.carry(first)
    assert signed["signed"] and not signed["can_edit"] and signed["temporary"][0]["text"] == held["text"]
    assert a.client.put(url, json={"picks": []}).status_code == 409

    # A temporary repair is never turned into "lasting"; it is closed with a name and a reason.
    assert a.client.put(f"/repairs/ticket/{temporary}", json={"answer": "lasting"}).status_code == 409
    close = f"/repairs/{held['repair_id']}/close"
    assert a.client.post(close, json={"how": "accepted", "reason": "", "your_name": "Sample Ana"}).status_code == 422
    second = a.draft(hours_back=1)
    assert a.carry(second)["temporary"], "it stays on every handover"
    closed = a.ok("POST", close, json={"how": "replaced", "reason": "New sensor bracket fitted", "your_name": "Sample Ana"})
    assert closed["closed_name"] == "Sample Ana" and closed["closed_how"] == "replaced"
    assert a.client.post(close, json={"how": "accepted", "reason": "again", "your_name": "x"}).status_code == 409
    assert a.carry(second)["temporary"] == [] and a.ok("GET", f"/machines/{a.filler}/repairs")["items"] == []
    assert a.carry(first) == signed, "a signed handover keeps what it was signed with"
    assert "Cable tie holds the sensor" in a.ok("GET", f"/handovers/{first}/text")["text"]

    # Another company sees none of it.
    for path in (url, f"/lines/{a.line}/repairs", f"/machines/{a.filler}/repairs", f"/lines/{a.line}/carried-over"):
        assert b.client.get(path).status_code == 404, path
    assert b.client.put(f"/repairs/ticket/{unsaid}", json={"answer": "temporary"}).status_code == 404
    assert b.client.post(close, json={"how": "accepted", "reason": "x", "your_name": "x"}).status_code == 404
    assert b.ok("GET", f"/repairs/ticket/{temporary}")["answer"] is None


def test_the_weekly_review_and_the_shift_report_with_no_calendar_say_days(companies):
    a, b = companies
    opened = datetime.now(timezone.utc) - timedelta(days=9)
    a.ok("POST", "/incidents", json={"title": "Capper chuck slips", "machine_id": a.filler, "severity": 2,
                                     "started_at": opened.isoformat()})
    a.fix("Shim under the chuck", "temporary")
    fresh = a.ok("GET", f"/lines/{a.line}/carried-over")
    assert fresh["calendar"] is False and fresh["temporary"] == []
    assert [(i["machine_name"], i["carried"]["unit"]) for i in fresh["open"]] == [("Filler", "days")]
    a.sql("update repair_answer set answered_at = now() - interval '8 days' where tenant_id = :t")
    old = a.ok("GET", f"/lines/{a.line}/carried-over")
    assert [r["what"] for r in old["temporary"]] == ["Shim under the chuck"]
    assert old["temporary"][0]["carried"]["count"] >= 8
    assert b.ok("GET", f"/lines/{b.line}/carried-over") == {"temporary": [], "open": [], "calendar": False}

    report = a.ok("POST", f"/lines/{a.line}/shift-reports", json={"shift": "current"})["id"]
    before = a.carry(report, "report")
    assert before["safety"]["answered"] is False
    assert [i["carried"]["unit"] for i in before["temporary"]] == ["days"]
    a.ok("PATCH", f"/shift-reports/{report}", json={"safety_events": 0})
    assert a.carry(report, "report")["safety"] == {**before["safety"], "answered": True, "none": True, "events": 0}
    a.ok("POST", f"/shift-reports/{report}/sign", json={"name": "Sample Ana"})
    signed = a.carry(report, "report")
    a.ok("POST", f"/repairs/{signed['temporary'][0]['repair_id']}/close",
         json={"how": "accepted", "reason": "Runs fine until the rebuild", "your_name": "Sample Ana"})
    assert a.carry(report, "report") == signed
    assert b.client.get(f"/handover-carry/report/{report}").status_code == 404
    with pytest.raises(Exception, match="signed"):
        a.sql("update handover_carry set safety_note = 'late' where tenant_id = :t and handover_kind = 'report'")
