"""The five first-week exercises: the starter fails, the known answer passes, and each has its task text."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
EXERCISES = sorted((REPO / "docs" / "onboarding" / "exercises").glob("[0-9]-*"))


def run(folder: Path, solution: bool) -> subprocess.CompletedProcess:
    env = {**os.environ, "FIRST_WEEK_SOLUTION": "1" if solution else "0"}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--import-mode=importlib",
                           str(folder / "check.py")], cwd=REPO, env=env, capture_output=True, text=True)


def test_there_are_five():
    assert [p.name[0] for p in EXERCISES] == ["1", "2", "3", "4", "5"]


@pytest.mark.parametrize("folder", EXERCISES, ids=lambda p: p.name)
def test_the_known_answer_passes(folder):
    out = run(folder, solution=True)
    assert out.returncode == 0, out.stdout + out.stderr


@pytest.mark.parametrize("folder", EXERCISES, ids=lambda p: p.name)
def test_the_starter_fails_so_the_check_checks_something(folder):
    assert run(folder, solution=False).returncode != 0


@pytest.mark.parametrize("folder", EXERCISES, ids=lambda p: p.name)
def test_each_has_task_text_naming_real_code(folder):
    task = (folder / "TASK.md").read_text(encoding="utf-8")
    assert "make first-week N=" + folder.name[0] in task
    real = [w.strip("`,.:)(") for w in task.split() if "/" in w and w.strip("`,.:)(").split("/")[0] in ("packages", "services", "docs", "apps")]
    assert real, "TASK.md must point at real code to read"
    missing = [r for r in real if not (REPO / r.split(" ")[0]).exists()]
    assert not missing, f"TASK.md names paths that do not exist: {missing}"
