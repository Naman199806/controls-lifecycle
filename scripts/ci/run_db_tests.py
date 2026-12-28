#!/usr/bin/env python3
"""Runs every API and worker test file that needs Postgres, each on its own fresh database.

These tests skip themselves when there is no database, so a file nobody named in a workflow was green for months
without running once (Dec 2026: 64 files, three of them broken). This finds the files by itself.

    STORE_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres python scripts/ci/run_db_tests.py
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = ("services/api/tests", "services/worker/tests")
NEEDS_DB = re.compile(r"STORE_TEST_DATABASE_URL|\bengine\b")
NO_DB = re.compile(r"^SKIPPED .*(STORE_TEST_DATABASE_URL|no database|needs Postgres)", re.M | re.I)


def files(root: Path = ROOT) -> list[Path]:
    return [f for d in FOLDERS for f in sorted((root / d).glob("test_*.py"))
            if NEEDS_DB.search(f.read_text(encoding="utf-8"))]


def _sql(url: str, statement: str) -> None:
    import psycopg

    with psycopg.connect(url, autocommit=True) as c:
        c.execute(statement)


def run(job: tuple[int, Path], url: str) -> tuple[Path, bool, str]:
    n, f = job
    name = f"db_tests_{n}"
    _sql(url, f"drop database if exists {name} with (force)")
    _sql(url, f"create database {name}")
    env = {**os.environ, "STORE_TEST_DATABASE_URL": f"{url.rsplit('/', 1)[0]}/{name}"}
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", str(f.relative_to(ROOT))],
                       cwd=ROOT, env=env, capture_output=True, text=True)
    _sql(url, f"drop database if exists {name} with (force)")
    out = p.stdout + p.stderr
    return f, p.returncode in (0, 5) and not NO_DB.search(out), out


def main() -> int:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        print("STORE_TEST_DATABASE_URL is not set: these tests would only skip")
        return 1
    todo = files()
    with ThreadPoolExecutor(int(os.environ.get("DB_TEST_WORKERS", "4"))) as pool:
        done = list(pool.map(lambda job: run(job, url), enumerate(todo)))
    bad = [(f, out) for f, ok, out in done if not ok]
    for f, _, out in done:
        print(f"{f.relative_to(ROOT)}: {out.strip().splitlines()[-1] if out.strip() else 'no output'}")
    for f, out in bad:
        print(f"\n===== {f.relative_to(ROOT)}\n{out[-6000:]}")
    print(f"\n{len(done)} files with database tests, {len(bad)} failed")
    return 1 if bad or not done else 0


if __name__ == "__main__":
    sys.exit(main())
