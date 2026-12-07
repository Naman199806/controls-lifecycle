"""Plan (dedupe, resume, limit, estimate) and run (outcomes, checkpoint, budget stop)."""
from __future__ import annotations

import bootstrap_fakes  # noqa: F401  (first: puts the repo root on sys.path)

import json

import pytest
from ai.evals.cost import Price

from scripts.catalog_bootstrap import runner
from scripts.catalog_bootstrap.budget import Budget, BudgetExceeded
from scripts.catalog_bootstrap.checkpoint import Checkpoint
from scripts.catalog_bootstrap.seeds import SeedPart
from scripts.catalog_bootstrap.sources import VendorSources

PRICE = Price(3.00, 15.00)
SOURCES = {
    "Rockwell Automation": VendorSources(["rockwellautomation.com"],
                                         ["https://www.rockwellautomation.com/p/{catalog_number}"]),
    "Siemens": VendorSources(["siemens.com"], ["https://sieportal.siemens.com/d/{catalog_number}"]),
}
PARTS = [SeedPart("Rockwell Automation", "1756-L61", "ControlLogix"),
         SeedPart("Rockwell Automation", "1756-L62", "ControlLogix"),
         SeedPart("Rockwell Automation", "1756-L63", "ControlLogix"),
         SeedPart("Siemens", "6ES7315-2AH14-0AB0", "S7-300")]


def plan(**kw):
    kw.setdefault("confirmed", set())
    kw.setdefault("done", set())
    kw.setdefault("limit", None)
    return runner.build_plan(PARTS, sources=SOURCES, price=PRICE, **kw)


def test_plan_skips_confirmed_and_done_then_applies_limit():
    p = plan(confirmed={("Rockwell Automation", "1756-L61")}, done={"Siemens|6ES7315-2AH14-0AB0"}, limit=1)
    assert [i.part.catalog_number for i in p.items] == ["1756-L62"]
    assert p.skipped_confirmed == 1 and p.skipped_done == 1 and p.over_limit == 1
    assert p.items[0].urls == ["https://www.rockwellautomation.com/p/1756-L62"]
    assert p.worst_case_usd > p.expected_usd > 0


def test_plan_without_sources_for_a_vendor_has_no_urls_and_no_cost():
    p = runner.build_plan([SeedPart("Mitsubishi Electric", "Q02CPU", "MELSEC Q")], sources=SOURCES,
                          price=PRICE, confirmed=set(), done=set(), limit=None)
    assert p.items[0].urls == [] and p.worst_case_usd == 0


def test_format_plan_mentions_counts_and_cost():
    text = runner.format_plan(plan(), max_spend_usd=2.5)
    assert "4 parts to research" in text and "ControlLogix" in text and "$2.50" in text
    assert "DRY RUN" in text


class Research:
    """Scripted research step. Like the live one, it charges the budget for what it spends."""

    def __init__(self, results, budget=None, charge=0.0):
        self.results = list(results)
        self.seen = []
        self.budget, self.charge = budget, charge

    def __call__(self, part, urls):
        self.seen.append(part.catalog_number)
        if self.budget is not None:
            self.budget.add(self.charge)
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


OK = {"extraction_id": "x1", "proposal_status": "proposed", "verified": True, "cost_usd": 0.01}
UNVERIFIED = {"extraction_id": "x2", "proposal_status": "rejected", "verified": False, "cost_usd": 0.01}
NONE = {"extraction_id": None, "proposal_status": "rejected", "verified": False, "cost_usd": 0.01}
NOSRC = {"extraction_id": None, "proposal_status": "insufficient_sources", "verified": False, "cost_usd": 0}


def test_run_records_each_outcome(tmp_path):
    cp = Checkpoint(tmp_path / "cp.jsonl")
    research = Research([OK, UNVERIFIED, NONE, NOSRC])
    s = runner.run_plan(plan(), research=research, budget=Budget(10.0), checkpoint=cp)
    assert [r["outcome"] for r in cp.load().values()] == [
        "proposed", "queued_unverified", "nothing_found", "no_sources"]
    assert s.counts == {"proposed": 1, "queued_unverified": 1, "nothing_found": 1, "no_sources": 1}
    assert s.stopped_reason is None and s.queued_for_review == 2


def test_failed_part_is_not_marked_done(tmp_path):
    cp = Checkpoint(tmp_path / "cp.jsonl")
    s = runner.run_plan(plan(limit=2), research=Research([RuntimeError("boom"), OK]),
                        budget=Budget(10.0), checkpoint=cp)
    assert s.counts == {"failed": 1, "proposed": 1}
    assert cp.done_keys() == {"Rockwell Automation|1756-L62"}


def test_budget_stops_before_a_part_that_could_overrun(tmp_path):
    p = plan()
    per_part = p.items[0].worst_case_usd
    budget = Budget(per_part * 2.5)
    research = Research([OK, OK, OK, OK], budget=budget, charge=per_part)
    s = runner.run_plan(p, research=research, budget=budget, checkpoint=Checkpoint(tmp_path / "cp.jsonl"))
    assert s.stopped_reason == "budget"
    assert research.seen == ["1756-L61", "1756-L62"]  # third would need more than what is left


def test_budget_exceeded_inside_a_part_stops_the_run(tmp_path):
    cp = Checkpoint(tmp_path / "cp.jsonl")
    research = Research([OK, BudgetExceeded("cap")])
    s = runner.run_plan(plan(), research=research, budget=Budget(10.0), checkpoint=cp)
    assert s.stopped_reason == "budget" and research.seen == ["1756-L61", "1756-L62"]
    assert cp.done_keys() == {"Rockwell Automation|1756-L61"}


def test_checkpoint_round_trip_and_spend(tmp_path):
    cp = Checkpoint(tmp_path / "sub" / "cp.jsonl")
    assert cp.load() == {} and not cp.exists()
    cp.append({"key": "a", "outcome": "proposed", "cost_usd": 0.5})
    cp.append({"key": "b", "outcome": "failed", "cost_usd": 0.25})
    cp.append({"key": "b", "outcome": "nothing_found", "cost_usd": 0.25})  # retried on resume
    assert cp.done_keys() == {"a", "b"} and cp.total_spent_usd() == pytest.approx(1.0)
    lines = (tmp_path / "sub" / "cp.jsonl").read_text().splitlines()
    assert all(json.loads(line)["key"] for line in lines)


def test_checkpoint_ignores_a_torn_last_line(tmp_path):
    path = tmp_path / "cp.jsonl"
    path.write_text('{"key": "a", "outcome": "proposed"}\n{"key": "b", "outc')
    assert Checkpoint(path).done_keys() == {"a"}
