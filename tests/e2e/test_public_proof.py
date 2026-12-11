"""E2E (brief 160): proof on public data, on synthetic files with the public datasets' columns.

The whole replay as scripts/public_proof/run.py runs it on the real downloads: a throwaway tenant on Postgres, both
heavy-clay stop logs through the table import API as one line, rules.impact against the independent OEE number,
the cockpit ranking on the "before" log, the PIADE downtime intervals imported per machine and walked forward
through the back-up time rule, and the input checks on every import. Then the results schema, the hand-checkable
numbers, determinism (two runs, identical JSON) and the rendered page.

Real Postgres via STORE_TEST_DATABASE_URL (skips otherwise). Synthetic files only (tests/public_proof/fixtures).
No network, no LLM. Read-only toward plant systems.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "public_proof" / "fixtures"
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    import api.db
    from scripts.public_proof import run

    # run.App points api.db.get_engine at this module's database for good; put it back so later modules
    # (each on a fresh database, tests/e2e/conftest.py) don't reach this one after it is dropped.
    real_get_engine = api.db.get_engine
    eng = run.connect(url)
    try:
        yield eng
    finally:
        api.db.get_engine = real_get_engine
        eng.dispose()


@pytest.fixture(scope="module")
def results(engine):
    from scripts.public_proof import run

    return run.run(FIX, engine, verify=False)


def test_results_schema(results):
    assert results["errors"] == []
    assert set(results) >= {"method_version", "rules", "datasets", "heavy_clay", "piade", "errors", "method_notes"}
    for key in ("heavy_clay", "piade"):
        ds = results["datasets"][key]
        assert set(ds) >= {"title", "authors", "doi", "url", "version", "licence", "files"}
        assert ds["licence"] == "CC BY 4.0" and ds["url"] == f"https://doi.org/{ds['doi']}"
        for f in ds["files"].values():
            assert len(f["sha256"]) == 64 and f["pinned"] is False       # synthetic files are not the pinned ones
    hc = results["heavy_clay"]
    assert set(hc) >= {"files", "import", "impact", "what_to_fix_first", "input_checks"}
    assert set(hc["impact"]) >= {"ours", "independent", "gap_minutes_per_month", "gap_pct", "windows"}
    bt = results["piade"]["backtest"]
    for block in [bt["overall"], *bt["by_machine"].values()]:
        assert set(block) >= {"stops", "estimated", "not_enough_history", "app", "baseline_same_stops", "leaks"}
        assert set(block["app"]) == {"median_abs_error_minutes", "upper_bound_coverage"}


def test_heavy_clay_imported_as_published_and_impact_matches_the_oee_record(results):
    hc = results["heavy_clay"]
    before, after = hc["import"]["before"], hc["import"]["after"]
    assert (before["imported"], before["stored"], before["skipped"]) == (35, 35, 0)
    assert (after["imported"], after["stored"], after["skipped"]) == (25, 25, 0)   # blank export rows not counted
    assert before["stop_types_kept"] and after["stop_types_kept"]
    assert (before["stored_planned"], before["stored_unplanned"]) == (5, 30)
    assert before["mapped_by_person"] == {"Productcode": "notes", "Stop": "fault_code", "StopGroup": "reason"}
    assert before["matched_machines"] == 35
    imp = hc["impact"]
    # 400 unplanned min over 12 days and 220 over 14 days, per 30 days: 1000 - 471.4 = 528.6 on both sides
    assert imp["ours"]["status"] == "ok" and imp["ours"]["source"] == "stops"
    assert imp["ours"]["recovered_minutes_per_month"] == 528.6
    assert imp["independent"]["recovered_minutes_per_month"] == 528.6
    assert imp["gap_minutes_per_month"] == 0.0
    assert (imp["ours"]["mttr_before_minutes"], imp["ours"]["mttr_after_minutes"]) == (13.3, 11.0)


def test_what_to_fix_first_ranks_the_before_log_and_reports_the_change(results):
    w = results["heavy_clay"]["what_to_fix_first"]
    assert [x["label"] for x in w["top"]] == ["CUTTER · WIRE ROLL REPLACEMENT", "HACKING STATION · MECHANICAL FAILURE",
                                               "HACKING STATION · MANUAL BRICK HANDLING"]
    assert [x["change_pct"] for x in w["top"]] == [-57.0, -31.0, -100.0]
    assert "Lean Six Sigma" in w["credit"] and "Racklore played no part" in w["credit"]


def test_back_up_time_backtest_walks_forward_without_leaks(results):
    bt = results["piade"]["backtest"]
    assert results["piade"]["downtime_stops"] == 80 and results["piade"]["type_counts"]["production"] == 80
    o = bt["overall"]
    assert o["stops"] == 80 and o["estimated"] + o["not_enough_history"] == 80
    assert o["leaks"] == {"used_started_after": 0, "used_still_running": 0}
    si = results["piade"]["sample_info"]
    assert (si["per_machine"], si["sampled"], si["of_stops"]) == (1000, 80, 80) and si["reduced_from"] == 2000 and si["seed"]   # all, under 1,000
    assert list(bt["by_machine"]) == ["s_1", "s_2"]
    # s_2's A_005 stops all last 3 min: once it has 3 past stops the rule is exact
    assert bt["by_machine"]["s_2"]["app"]["median_abs_error_minutes"] == 0.0
    assert o["app"]["median_abs_error_minutes"] is not None
    assert o["baseline_same_stops"]["median_abs_error_minutes"] is not None


def test_input_checks_count_flags_and_exclude_nothing(results):
    for block in [*results["heavy_clay"]["input_checks"].values(), *results["piade"]["input_checks"].values()]:
        assert block["excluded"] == 0 and block["checked"] > 0
        assert block["flagged_rows"] <= block["checked"]


def test_two_runs_give_identical_results_and_the_page_renders(engine, results, tmp_path):
    from scripts.public_proof import page, run

    again = run.run(FIX, engine, verify=False)
    assert json.dumps(again, sort_keys=True) == json.dumps(results, sort_keys=True)
    out = tmp_path / "proof.html"
    page.write(results, out)
    html = out.read_text(encoding="utf-8")
    assert "528.6" in html and "10.5281/zenodo.24553268" in html and "$" not in html
