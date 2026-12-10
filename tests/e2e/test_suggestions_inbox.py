"""E2E (brief 154): one suggestions inbox for a line, from the weekly run to a person's decision.

Plant and line through the plants API -> the weekly run (worker.jobs_suggestions with the real rules.suggestions
adapters) reads a month of the line's synthetic records: the filler's E-101 stops (repeat stops worth a problem
report, and a rise this week after a PLC change), an open PM optimiser recommendation, a discontinued controller with
no spare -> the Review queue's Suggestions filter lists four cards for the line, each with its why and its records ->
a planner accepts the repeat-stop card and gets the incident page pre-filled; rejects the spare card with a reason ->
the next run (the PM recommendation was decided on its own page meanwhile) suggests nothing twice: the open card is
refreshed, the accepted and rejected findings stay quiet, the PM card expires because its finding is gone.
In-memory store stand-ins (services/api/tests); no network, no LLM. Read-only toward plant systems.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
NOW = datetime(2027, 1, 11, 5, 30, tzinfo=timezone.utc)          # Monday, the weekly beat
FILLER = "aaaaaaaa-0000-0000-0000-0000000000f1"


class LineRecords:
    """What the line's records say, in the shapes worker.jobs_suggestions reads (store.kpis, pm_plans, spares,
    cockpit change records)."""

    def __init__(self, line_id: str):
        from rules import suggestions as sg
        from rules.kpi import Stop

        def stop(i, days_ago, minutes):
            t = NOW - timedelta(days=days_ago)
            return Stop(line_id=line_id, machine_id=FILLER, start=t, end=t + timedelta(minutes=minutes), planned=False,
                        reason_code="E-101", reason_text="Bottle jam at star wheel", ref=f"downtime_event:{i}")

        self.stop_list = [stop(1, 12, 20), stop(2, 5, 35), stop(3, 3, 40), stop(4, 1, 30)]
        self.recs = [sg.PmRec(id="rec-7", machine_id=FILLER, machine="Filler", title="Replace star wheel guide",
                              action="shorten", current_interval_days=60, proposed_interval_days=30, data_status="ok",
                              rule_id="PM-R3", status="proposed", reasons=("Wear-out failures: B10 life is 31 days",),
                              evidence=(("work_order:wo-11", "2026-12-20 guide worn"),))]
        self.spare_list = [sg.SpareRisk(catalog_number="1756-L61/B", description="ControlLogix controller",
                                        priority="critical", shortfall=1, target_qty=1, on_shelf=0, installed_qty=1,
                                        lifecycle_status="discontinued", action="Buy remaining stock or plan migration",
                                        reasons=("Discontinued: raises the target",),
                                        devices=(("device:plc-1", "PLC-1 on Filler"),))]
        self.change_list = [sg.ChangeRec(ref="plc_change:pc-3", when=NOW - timedelta(days=6),
                                         title="PLC change on Filler (rung 14)", machine_id=FILLER)]

    def machine_names(self, line_id):
        return {FILLER: "Filler"}

    def stops(self, line_id, since, until):
        return [s for s in self.stop_list if since <= s.start < until]

    def pm_recommendations(self, line_id):
        return list(self.recs)

    def spares(self, line_id, now):
        return "plant-1", list(self.spare_list)

    def changes(self, line_id, since):
        return [c for c in self.change_list if c.when >= since]


@pytest.fixture
def env(monkeypatch):
    import store
    import store.suggestions  # noqa: F401  (import the real module before the fake replaces the attribute)

    from api.routes import plants, suggestions
    from suggestions_fake import FakeSuggestions
    from v3_harness import TENANT_A, USER_A, install_fake_store, make_client, principal

    install_fake_store(monkeypatch)
    fake = FakeSuggestions()
    fake.now = NOW + timedelta(hours=1)                  # the planner decides an hour after the run
    monkeypatch.setattr(store, "suggestions", fake, raising=False)
    c, who = make_client(plants.router, suggestions.router)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "review:read", "review:write"}))
    pid = c.post("/plants", json={"name": "Synthetic Bottling Co"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Bottling line 3"}).json()["id"]
    fake.line_names[lid] = "Bottling line 3"
    return c, fake, lid, SimpleNamespace(tenant_id=TENANT_A, user_id=USER_A)


def test_weekly_run_to_inbox_to_decision_and_no_repeats(env):
    from worker import jobs_suggestions as js

    c, _, lid, session = env
    records = LineRecords(lid)

    out = js.run_line(records, js.StoreSuggestionRepo(session), UUID(lid), NOW)
    assert out == {"created": 4, "refreshed": 0, "expired": 0, "producers_failed": 0}

    inbox = c.get("/suggestions").json()
    assert inbox["counts"] == {"all": 4, "repeat_stop": 1, "pm_change": 1, "spare_at_risk": 1, "week_change": 1}
    cards = {x["kind"]: x for x in inbox["items"]}
    assert {x["line_name"] for x in inbox["items"]} == {"Bottling line 3"}
    rep = cards["repeat_stop"]
    assert rep["title"] == "Open a problem report: E-101 on Filler"
    assert [x["ref"] for x in rep["citations"]] == [f"downtime_event:{i}" for i in (1, 2, 3, 4)]
    wk = cards["week_change"]
    assert "PLC change on Filler (rung 14)" in wk["why"] and wk["citations"][0]["ref"] == "plc_change:pc-3"
    assert cards["pm_change"]["title"] == "Shorten PM on Filler: Replace star wheel guide (60 to 30 days)"
    assert cards["spare_at_risk"]["citations"] == [{"ref": "device:plc-1", "label": "PLC-1 on Filler"}]
    assert all(x["rule"] and x["why"] and x["status"] == "open" for x in inbox["items"])

    took = c.post(f"/suggestions/{rep['id']}/accept").json()
    assert took["href"] == f"/incidents/new?machine={FILLER}&code=E-101&source=machine"
    no = c.post(f"/suggestions/{cards['spare_at_risk']['id']}/reject",
                json={"reason": "A spare is on order from the distributor"})
    assert no.status_code == 200 and no.json()["status"] == "rejected"

    records.recs = []                                    # the PM recommendation was decided on the PM page
    again = js.run_line(records, js.StoreSuggestionRepo(session), UUID(lid), NOW + timedelta(hours=3))
    assert again == {"created": 0, "refreshed": 1, "expired": 1, "producers_failed": 0}
    # the accepted repeat stops and the rejected spare stay quiet; the PM card expired; the week card was refreshed
    still = c.get("/suggestions").json()
    assert [x["kind"] for x in still["items"]] == ["week_change"] and still["counts"]["all"] == 1
    gone = c.get("/suggestions", params={"status": "expired"}).json()["items"]
    assert [(x["kind"], x["expired_reason"]) for x in gone] == [("pm_change", "No longer found in the records")]
    assert [x["reject_reason"] for x in c.get("/suggestions", params={"status": "rejected"}).json()["items"]] == [
        "A spare is on order from the distributor"]
