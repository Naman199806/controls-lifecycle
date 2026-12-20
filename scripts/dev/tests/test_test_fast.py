import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_fast  # noqa: E402

REPO = test_fast.REPO


def labels(files):
    return [r[1] for r in test_fast.pick(files)[0]]


def test_one_package_runs_one_suite():
    assert labels(["packages/rules/src/rules/kpi.py"]) == ["rules"]


def test_two_packages_run_both_once_in_table_order():
    files = ["services/api/src/api/main.py", "packages/parser/a.py", "packages/parser/b.py"]
    assert labels(files) == ["parser", "api"]


def test_docs_and_briefs_run_nothing_and_say_nothing():
    rules, notes = test_fast.pick(["docs/quickstart.md", "tasks/1.md", "map/x/y.md", "README.md"])
    assert rules == [] and notes == []


def test_ci_files_say_let_ci_run_everything():
    rules, notes = test_fast.pick([".github/workflows/ci.yml"])
    assert rules == [] and "CI" in notes[0]


def test_web_runs_the_web_suite():
    assert labels(["apps/web/features/x.tsx"]) == ["web"]


def test_every_folder_ci_runs_a_job_for_has_a_rule():
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    folders = set(re.findall(r"working-directory:\s*((?:packages|services)/[\w/-]+)", ci))
    missing = sorted(f for f in folders if not any(r[0] == f + "/" for r in test_fast.RULES))
    assert not missing, f"ci.yml has a job for {missing} but scripts/dev/test_fast.py has no rule: add one"


def test_every_rule_points_at_a_real_folder():
    for prefix, label, cwd, _ in test_fast.RULES:
        assert (REPO / prefix).is_dir(), f"{label}: {prefix} does not exist"
        assert (REPO / cwd).is_dir(), f"{label}: {cwd} does not exist"
