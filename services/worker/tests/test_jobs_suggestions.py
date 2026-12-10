"""run_suggestions (brief 154) with an in-memory line reader and repo: every producer feeds the inbox, a second run
does not suggest the same finding twice, a finding that goes away expires, a failing producer expires nothing of
its kind, and the rest still run. Synthetic data; no database, no network, no model."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from rules import suggestions as sg
from rules.kpi import Stop
from worker import jobs_suggestions as js

UTC = timezone.utc
NOW = datetime(2027, 1, 11, 5, 30, tzinfo=UTC)
LINE = UUID("11111111-1111-1111-1111-111111111111")
FILLER = "aaaaaaaa-0000-0000-0000-000000000001"


def stop(i, days_ago, minutes=30, code="E-101"):
    t = NOW - timedelta(days=days_ago)
    return Stop(line_id=str(LINE), machine_id=FILLER, start=t, end=t + timedelta(minutes=minutes), planned=False,
                reason_code=code, reason_text=None, ref=f"downtime_event:{i}")


class Reader:
    def __init__(self):
        self.stop_list = [stop(1, 6), stop(2, 4), stop(3, 2)]          # 3 stops, 2 repeats; 90 min this week
        self.recs = [sg.PmRec(id="rec-1", machine_id=FILLER, machine="Filler", title="Lube chain", action="extend",
                              current_interval_days=14, proposed_interval_days=21, data_status="ok", rule_id="PM-R3",
                              status="proposed", reasons=("Failures are far apart",))]
        self.spare_list = [sg.SpareRisk(catalog_number="1756-L61/B", description=None, priority="critical",
                                        shortfall=1, target_qty=1, on_shelf=0, installed_qty=1,
                                        lifecycle_status="discontinued", action="Buy", reasons=("Discontinued",),
                                        devices=(("device:d1", "PLC on Filler"),))]
        self.fail: set[str] = set()
        self.calls = 0

    def machine_names(self, line_id):
        return {FILLER: "Filler"}

    def stops(self, line_id, since, until):
        self.calls += 1
        if "stops" in self.fail:
            raise RuntimeError("stop log down")
        return [s for s in self.stop_list if since <= s.start < until]

    def pm_recommendations(self, line_id):
        return list(self.recs)

    def spares(self, line_id, now):
        if "spares" in self.fail:
            raise RuntimeError("spares down")
        return "plant-1", list(self.spare_list)

    def changes(self, line_id, since):
        return []


class Repo:
    """In-memory store.suggestions: one open card per key, like the partial unique index."""

    def __init__(self):
        self.rows: dict[str, dict] = {}

    def for_sync(self, line_id, now):
        return [sg.Existing(id=i, kind=r["kind"], dedupe_key=r["key"], status=r["status"], expires_at=r["expires_at"],
                            decided_at=r.get("decided_at")) for i, r in self.rows.items()]

    def apply(self, line_id, plan, now):
        made = 0
        for d in plan.create:
            if any(r["key"] == d.dedupe_key and r["status"] == "open" for r in self.rows.values()):
                continue
            self.rows[str(uuid4())] = {"kind": d.kind, "key": d.dedupe_key, "status": "open", "why": d.why,
                                       "expires_at": plan.expires_at, "title": d.title}
            made += 1
        for i, d in plan.refresh:
            self.rows[i].update(why=d.why, expires_at=plan.expires_at)
        for i, why in plan.expire:
            self.rows[i].update(status="expired", expired_reason=why)
        return {"created": made, "refreshed": len(plan.refresh), "expired": len(plan.expire)}

    def open(self):
        return sorted(r["key"] for r in self.rows.values() if r["status"] == "open")


def test_every_producer_feeds_the_inbox_and_a_second_run_does_not_repeat_them():
    reader, repo = Reader(), Repo()
    out = js.run_line(reader, repo, LINE, NOW)
    assert out == {"created": 4, "refreshed": 0, "expired": 0, "producers_failed": 0}
    assert repo.open() == ["pm_change:rec-1", f"repeat_stop:{FILLER}:E-101", "spare_at_risk:1756-L61/B",
                           f"week_change:{FILLER}|E-101:2027-01-04"]
    assert reader.calls == 1                                    # the stop log is read once per line
    again = js.run_line(reader, repo, LINE, NOW + timedelta(hours=1))
    assert (again["created"], again["refreshed"]) == (0, 4)
    assert len(repo.rows) == 4


def test_a_finding_that_goes_away_expires_and_a_failing_producer_expires_nothing_of_its_kind():
    reader, repo = Reader(), Repo()
    js.run_line(reader, repo, LINE, NOW)
    reader.recs = []                                            # the PM recommendation was decided on its page
    reader.fail = {"spares"}                                     # spares source is down this run
    out = js.run_line(reader, repo, LINE, NOW + timedelta(hours=1))
    assert out["producers_failed"] == 1 and out["expired"] == 1
    gone = [r for r in repo.rows.values() if r["status"] == "expired"]
    assert [(r["key"], r["expired_reason"]) for r in gone] == [("pm_change:rec-1", sg.EXPIRED_NOT_FOUND)]
    assert "spare_at_risk:1756-L61/B" in repo.open()


def test_stops_down_skips_both_stop_producers_but_the_others_run():
    reader, repo = Reader(), Repo()
    reader.fail = {"stops"}
    out = js.run_line(reader, repo, LINE, NOW)
    assert out["producers_failed"] == 2 and repo.open() == ["pm_change:rec-1", "spare_at_risk:1756-L61/B"]


def test_a_rejected_finding_is_not_suggested_again_soon():
    reader, repo = Reader(), Repo()
    js.run_line(reader, repo, LINE, NOW)
    for r in repo.rows.values():
        if r["kind"] == "spare_at_risk":
            r.update(status="rejected", decided_at=NOW)
    out = js.run_line(reader, repo, LINE, NOW + timedelta(days=7))
    assert out["created"] == 0 and "spare_at_risk:1756-L61/B" not in repo.open()
    assert out["expired"] == 1                                   # last week's "what changed" card: a new week
    assert not any(k.startswith("week_change") for k in repo.open())


def test_the_task_is_registered_under_its_kind():
    assert js.run_suggestions.name == "worker.run_suggestions" and js.KIND == "run_suggestions"
