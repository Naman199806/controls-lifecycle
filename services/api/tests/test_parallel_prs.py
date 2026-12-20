"""Two branches that each add a route and a spec merge without a conflict (brief 298)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "parallel_prs.py"


def test_two_branches_each_adding_a_route_and_a_spec_merge_cleanly():
    done = subprocess.run([sys.executable, str(SCRIPT), "simulate"], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "with the merge driver: clean" in done.stdout
