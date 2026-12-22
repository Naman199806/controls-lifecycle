"""Brief 327: the nightly issue and the choice of load-seed scale on a pull request. No network, no database."""
from __future__ import annotations

import json
import re
from pathlib import Path

from tests.perf import nightly_issue, scale

REPO = Path(__file__).resolve().parents[2]


class FakeGh:
    def __init__(self, issues):
        self.issues, self.calls = issues, []

    def __call__(self, args, body=None):
        self.calls.append((args, body))
        return json.dumps(self.issues) if args[:2] == ["issue", "list"] else ""


def test_first_failure_opens_one_issue_with_the_numbers():
    gh = FakeGh([{"number": 3, "title": "something else"}])
    nightly_issue.report("Perf (load seed)", "| cockpit | 522 ms |", "https://example.invalid/run/1", gh)
    args, body = gh.calls[-1]
    assert args[:2] == ["issue", "create"] and nightly_issue.TITLE in args
    assert "Perf (load seed)" in body and "522 ms" in body and "https://example.invalid/run/1" in body


def test_next_failure_comments_on_the_same_issue():
    gh = FakeGh([{"number": 7, "title": nightly_issue.TITLE}])
    nightly_issue.report("chaos", "lost 2", "u", gh)
    args, body = gh.calls[-1]
    assert args[:3] == ["issue", "comment", "7"] and "lost 2" in body


def test_long_numbers_are_cut_and_empty_ones_are_said():
    gh = FakeGh([])
    nightly_issue.report("chaos", "x" * 100_000, "u", gh)
    assert len(gh.calls[-1][1]) < 65_000 and "cut" in gh.calls[-1][1]
    nightly_issue.report("chaos", "", "u", gh)
    assert "No numbers" in gh.calls[-1][1]


def test_each_nightly_workflow_reports_to_the_issue():
    for name in ("perf-load", "chaos", "flake-hunt"):
        text = (REPO / ".github" / "workflows" / f"{name}.yml").read_text(encoding="utf-8")
        assert "tests/perf/nightly_issue.py" in text, name
        assert "issues: write" in text and "refs/heads/main" in text, name


def test_pull_request_on_a_slow_route_runs_the_full_scale():
    assert scale.pick(["services/api/src/api/routes/cockpit.py"]) == "1.0"
    assert scale.pick(["packages/store/src/store/kpis.py"]) == "1.0"
    assert scale.pick(["db/migrations/0327_load_indexes.sql"]) == "1.0"
    assert scale.pick(["services/api/src/api/routes/tickets.py", "README.md"]) == "0.1"


def test_every_store_module_the_four_routes_read_is_on_the_list():
    routes = REPO / "services" / "api" / "src" / "api" / "routes"
    used: set[str] = set()
    for name in ("cockpit", "kpis", "weekly_review", "what_changed"):
        text = (routes / f"{name}.py").read_text(encoding="utf-8")
        for line in re.findall(r"^\s*from store import (.+?)(?:#.*)?$", text, re.M):
            used |= {part.split(" as ")[0].strip() for part in line.split(",")}
    assert used
    for module in {m for m in used if m[0].islower()}:        # classes such as StoreNotFound are not modules
        assert scale.pick([f"packages/store/src/store/{module}.py"]) == "1.0", module


def test_perf_load_asks_for_the_scale():
    text = (REPO / ".github" / "workflows" / "perf-load.yml").read_text(encoding="utf-8")
    assert "tests/perf/scale.py" in text
