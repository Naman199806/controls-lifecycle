"""`make test-fast`: run the tests a PR needs, picked from the files it changed.

    python scripts/dev/test_fast.py              changed files = this branch against origin/main, plus uncommitted work
    python scripts/dev/test_fast.py --list       only print what would run
    python scripts/dev/test_fast.py --files a b  pretend these files changed (tests, and for debugging)

The rule table below is the same choice CI makes: one job per package or service, run from that folder
(.github/workflows/ci.yml), so a change under `packages/rules/` runs the `rules` job's command and nothing else.
`scripts/dev/tests/test_test_fast.py` fails when a folder CI runs a job for has no rule here, so the two cannot drift.
CI still runs everything on GitHub; this is the local shortcut, not a replacement.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# prefix -> (label, working directory relative to the repo, command). The first matching prefix wins; order matters.
Rule = tuple[str, str, str, tuple[str, ...]]
RULES: tuple[Rule, ...] = (
    ("packages/parser/", "parser", "packages/parser", ("pytest", "-q")),
    ("packages/cad/", "cad", "packages/cad", ("pytest", "-q")),
    ("packages/rules/", "rules", "packages/rules", ("pytest", "-q")),
    ("packages/ai/", "ai", "packages/ai", ("pytest", "-q")),
    ("packages/jobqueue/", "jobqueue", "packages/jobqueue", ("pytest", "-q")),
    ("packages/store/", "store", "packages/store", ("pytest", "-q")),
    ("packages/reports/", "reports", "packages/reports", ("pytest", "-q")),
    ("packages/integrations/copia/", "copia", ".", ("pytest", "-q", "packages/integrations/copia/tests")),
    ("packages/integrations/sparetech/", "sparetech", ".", ("pytest", "-q", "packages/integrations/sparetech/tests")),
    ("services/api/", "api", "services/api", ("pytest", "-q")),
    ("services/worker/", "worker", "services/worker", ("pytest", "-q")),
    ("services/collector/", "collector", "services/collector", ("pytest", "-q")),
    ("services/plantsim/", "plantsim", ".", ("pytest", "-q", "services/plantsim")),
    ("db/", "db", ".", ("pytest", "-q", "db/tests")),
    ("tests/contracts/", "contracts", ".", ("pytest", "-q", "tests/contracts")),
    ("tests/e2e/", "e2e", ".", ("pytest", "-q", "tests/e2e")),
    ("tests/security/", "security", ".", ("pytest", "-q", "tests/security")),
    ("scripts/dev/", "dev tooling", ".", ("pytest", "-q", "scripts/dev/tests")),
    ("docs/onboarding/", "first-week exercises", ".", ("pytest", "-q", "scripts/dev/tests")),
    ("apps/web/", "web", "apps/web", ("npm", "test", "--silent")),
)
# Files whose change means "CI itself changed": say so instead of guessing.
EVERYTHING = ("Makefile", ".github/", "pyproject.toml", ".importlinter")
# Never needs a test run.
QUIET = ("docs/", "tasks/", "map/", ".md")


def pick(files: list[str]) -> tuple[list[Rule], list[str]]:
    """(rules to run, in table order and without repeats; notes for the human)."""
    chosen: dict[str, Rule] = {}
    notes: list[str] = []
    for f in sorted(set(files)):
        f = f.replace("\\", "/")
        rule = next((r for r in RULES if f.startswith(r[0])), None)
        if rule:
            chosen.setdefault(rule[1], rule)
        elif any(f == e or f.startswith(e) for e in EVERYTHING):
            notes.append(f"{f}: changes how CI or the whole repo runs; push and let CI run every suite")
        elif f.startswith("tests/browser/"):
            notes.append(f"{f}: browser specs run in CI; run your own with `npx playwright test <spec> --workers=1` in tests/browser")
        elif not any(f.startswith(q) or f.endswith(q) for q in QUIET):
            notes.append(f"{f}: no local suite maps to this path")
    order = {r[1]: i for i, r in enumerate(RULES)}
    return sorted(chosen.values(), key=lambda r: order[r[1]]), notes


def changed_files(base: str = "origin/main") -> list[str]:
    def git(*args: str) -> list[str]:
        out = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True)
        return [x for x in out.stdout.splitlines() if x]

    merge_base = subprocess.run(["git", "merge-base", base, "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    committed = git("diff", "--name-only", f"{merge_base or base}...HEAD")
    working = git("diff", "--name-only", "HEAD") + git("ls-files", "--others", "--exclude-standard")
    return committed + working


def command_for(rule: Rule) -> tuple[Path, list[str]]:
    _, _, cwd, cmd = rule
    argv = list(cmd)
    if argv[0] == "pytest":
        argv = [sys.executable, "-m", *argv]
    elif argv[0] == "npm" and sys.platform == "win32":
        argv[0] = "npm.cmd"
    return REPO / cwd, argv


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--files", nargs="*")
    ap.add_argument("--base", default="origin/main")
    args = ap.parse_args(argv)
    files = args.files if args.files is not None else changed_files(args.base)
    rules, notes = pick(files)
    print(f"{len(files)} changed file(s) -> {len(rules)} suite(s)")
    for n in notes:
        print(f"note: {n}")
    failed: list[str] = []
    for rule in rules:
        cwd, cmd = command_for(rule)
        print(f"\n== {rule[1]}: {' '.join(rule[3])}  (in {rule[2]})", flush=True)
        if args.list:
            continue
        if subprocess.run(cmd, cwd=cwd).returncode != 0:
            failed.append(rule[1])
    if failed:
        print("\nFAILED: " + ", ".join(failed))
        return 1
    print("\nnothing to run" if not rules else ("\nlisted only" if args.list else "\nall picked suites passed"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
