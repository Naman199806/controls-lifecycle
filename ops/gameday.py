"""Game day for the pilot runbooks (brief 279): make each incident, check we see it, check the runbook is usable.

    python ops/gameday.py

For every runbook in docs/runbooks/incidents it checks the sections, the numbered checks and fixes, and that each
endpoint the runbook names exists in contracts/openapi.json. Then it runs the drills (one ``test_drill_<scenario>`` per
runbook: they build the failure with synthetic data and assert our detection, alert or trace sees it) and prints one
line per incident. Exit code 0 only when every incident passes. No network, no database, nothing is sent to anyone.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DRILLS = [("services/api", "tests/test_gameday.py"), ("ops/tests", "test_gameday_checker.py")]


def scenarios() -> dict:
    out = {}
    for rb in sorted((ROOT / "docs" / "runbooks" / "incidents").glob("*.md")):
        m = re.search(r"^Game-day scenario: `([a-z_]+)`", rb.read_text(encoding="utf-8"), re.M)
        out[m.group(1) if m else rb.stem] = rb.name
    return out


def run_drills() -> dict:
    """{scenario: passed} from pytest's per-test outcomes."""
    outcome: dict = {}
    for cwd, target in DRILLS:
        proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rA", "-p", "no:cacheprovider", target],
                              cwd=ROOT / cwd, capture_output=True, text=True)
        for status, name in re.findall(r"^(PASSED|FAILED|ERROR) \S*::test_drill_([a-z_]+)", proc.stdout, re.M):
            outcome[name] = status == "PASSED"
    return outcome


def lint() -> bool:
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_runbooks.py"],
                          cwd=ROOT / "ops", capture_output=True, text=True)
    print(proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else proc.stderr.strip())
    return proc.returncode == 0


def main() -> int:
    ok = lint()
    drills = run_drills()
    print(f"\n{'Incident':<28}{'Runbook':<42}Drill")
    for key, runbook in scenarios().items():
        passed = drills.get(key)
        ok = ok and bool(passed)
        print(f"{key:<28}{runbook:<42}{'PASS' if passed else ('FAIL' if passed is False else 'MISSING')}")
    print("\nGame day " + ("passed: every incident is detected and has a usable runbook." if ok else "FAILED."))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
