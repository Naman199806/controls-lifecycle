#!/usr/bin/env python3
"""Safe migrations (brief 287): every NEW migration must be backwards-compatible for one release.

The old API keeps serving while the new one rolls out (docs/ARCHITECTURE.md section 4: expand, migrate, contract),
so a migration may not take away anything the previous release reads or writes.

    python deploy/migration_check.py lint --base origin/main
    python deploy/migration_check.py time --base origin/main --database-url postgresql://.../scratch --scale 0.1

lint  looks at the migrations added since --base. It fails on a drop of a table or column, a rename, a column type
      change, SET NOT NULL, DROP SCHEMA, TRUNCATE; and on any edit, rename or delete of a migration already on --base
      (a migration that has shipped is history). A contract step (the second of a two-step) is allowed only when its
      file says which earlier migration it follows:   -- contract: 0123_expand_something.sql
      and that file is already on --base, so one full release has gone out with the new shape in place.
time  applies the base schema, loads the 274 load seed (tests/perf/loadseed.py), then applies each new migration in
      its own transaction and fails when one takes longer than --limit seconds (default 30).
Read-only toward plant systems: it only talks to the throwaway database it is given.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MIGRATIONS = "db/migrations"
LIMIT_SECONDS = 30.0
CONTRACT_RE = re.compile(r"^\s*--\s*contract:\s*(\S+\.sql)\s*$", re.M | re.I)

# (code, regex over comment-free, lower-cased SQL, plain advice). The second step of a two-step is the only way through.
RULES: list[tuple[str, str, str]] = [
    ("DROP_TABLE", r"\bdrop\s+table\b", "dropping a table breaks the release still running; stop using it first, drop it in a later release"),
    ("DROP_COLUMN", r"\bdrop\s+column\b", "dropping a column breaks the release still running; stop reading it first, drop it later"),
    ("RENAME", r"\brename\s+(?:to|column|constraint)\b|\balter\s+(?:table|view|index|type)\b[^;]*\brename\b",
     "a rename is a drop plus an add; add the new name, copy, switch the code, drop the old name in a later release"),
    ("ALTER_TYPE", r"\balter\s+column\b[^;]*\b(?:set\s+data\s+)?type\b", "changing a column type rewrites the table and breaks old writers; add a new column instead"),
    ("SET_NOT_NULL", r"\bset\s+not\s+null\b", "SET NOT NULL fails old writers that omit the column; add a default or enforce it in a later release"),
    ("DROP_SCHEMA", r"\bdrop\s+schema\b", "dropping a schema removes everything in it"),
    ("TRUNCATE", r"\btruncate\b", "truncate deletes data the previous release may still need"),
]


@dataclass(frozen=True)
class Finding:
    file: str
    code: str
    message: str

    def __str__(self) -> str:
        return f"{self.file}: {self.code}: {self.message}"


def strip_sql(sql: str) -> str:
    """Remove comments, string literals and dollar-quoted bodies, then lower-case, so keywords inside them do not count."""
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    sql = re.sub(r"--[^\n]*", " ", sql)
    sql = re.sub(r"(\$[A-Za-z_]*\$).*?\1", " ", sql, flags=re.S)
    sql = re.sub(r"'(?:[^']|'')*'", "''", sql)
    return sql.lower()


def _created_here(clean: str) -> set[str]:
    return {m.group(1).split(".")[-1].strip('"') for m in re.finditer(r"\bcreate\s+(?:temp(?:orary)?\s+|unlogged\s+)?table\s+(?:if\s+not\s+exists\s+)?([\w.\"]+)", clean)}


def lint_sql(name: str, sql: str, base_names: set[str]) -> list[Finding]:
    """Findings for one new migration. ``base_names`` are the migration files already on the base branch."""
    clean = strip_sql(sql)
    scratch = _created_here(clean)  # a table made and dropped inside the same file never reached any release
    found: list[Finding] = []
    for code, pattern, advice in RULES:
        for m in re.finditer(pattern, clean):
            if code == "DROP_TABLE":
                tail = re.match(r"\s*(?:if\s+exists\s+)?([\w.\"]+)", clean[m.end():])
                if tail and tail.group(1).split(".")[-1].strip('"') in scratch:
                    continue
            found.append(Finding(name, code, advice))
            break
    if not found:
        return []
    follows = CONTRACT_RE.search(sql)
    if follows:
        earlier = follows.group(1)
        if earlier not in base_names:
            return found + [Finding(name, "CONTRACT_REF", f"'-- contract: {earlier}' must name a migration already merged to the base branch (one release earlier)")]
        if earlier >= name:
            return found + [Finding(name, "CONTRACT_REF", f"'-- contract: {earlier}' must come before this migration")]
        return []
    return found


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, check=True, capture_output=True, text=True).stdout


def changes_since(base: str) -> tuple[list[str], list[str], set[str]]:
    """(added, touched, base_names): migrations added on this branch, existing ones edited/renamed/deleted, base's file names."""
    base_names = {Path(p).name for p in _git("ls-tree", "--name-only", base, MIGRATIONS + "/").split() if p.endswith(".sql")}
    added, touched = [], []
    for line in _git("diff", "--name-status", "--no-renames", f"{base}...HEAD", "--", MIGRATIONS).splitlines():
        status, path = line.split("\t", 1)
        if not path.endswith(".sql"):
            continue
        (added if status == "A" else touched).append(path)
    return sorted(added), sorted(touched), base_names


def lint(base: str) -> list[Finding]:
    added, touched, base_names = changes_since(base)
    out = [Finding(Path(p).name, "HISTORY_EDITED", "a migration already on the base branch was edited, renamed or deleted; add a new migration instead") for p in touched]
    for p in added:
        out += lint_sql(Path(p).name, (REPO / p).read_text(encoding="utf-8"), base_names)
    return out


# ---------------------------------------------------------------------------------------------------------- timing
def time_migrations(files: list[Path], apply) -> list[tuple[str, float]]:
    """Run ``apply(path)`` for each file and return (name, seconds). Kept apart from the database for unit tests."""
    out = []
    for f in files:
        t0 = time.perf_counter()
        apply(f)
        out.append((f.name, time.perf_counter() - t0))
    return out


def slow(timings: list[tuple[str, float]], limit: float = LIMIT_SECONDS) -> list[tuple[str, float]]:
    return [(n, s) for n, s in timings if s > limit]


def report(timings: list[tuple[str, float]], limit: float, scale: float) -> str:
    rows = "\n".join(f"| {n} | {s:.2f} | {'SLOW' if s > limit else 'ok'} |" for n, s in timings) or "| (no new migrations) | | |"
    return f"### New migrations on the load seed (scale {scale}, limit {limit:.0f} s)\n\n| migration | seconds | |\n|---|---|---|\n{rows}\n"


def run_time(base: str, url: str, scale: float, limit: float) -> int:
    import psycopg

    sys.path.insert(0, str(REPO))
    from tests.load.localdb import GRANTS, SHIM, libpq_url
    from tests.perf.loadseed import LoadSpec, seed_load

    url = libpq_url(url)
    added, _, base_names = changes_since(base)
    pgcrypto = 'create extension if not exists "pgcrypto";'
    with tempfile.TemporaryDirectory() as tmp, psycopg.connect(url, autocommit=True) as conn:
        conn.execute(SHIM.read_text(encoding="utf-8"))
        conn.execute("create table if not exists public.schema_migrations (filename text primary key, applied_at timestamptz not null default now())")
        has_pgcrypto = conn.execute("select 1 from pg_available_extensions where name = 'pgcrypto'").fetchone() is not None

        def apply(path: Path) -> None:
            sql = path.read_text(encoding="utf-8")
            if not has_pgcrypto:
                sql = sql.replace(pgcrypto, "")
            with conn.transaction():
                conn.execute(sql)
                conn.execute("insert into public.schema_migrations (filename) values (%s)", (path.name,))

        for name in sorted(base_names):  # the schema as the previous release shipped it
            (Path(tmp) / name).write_text(_git("show", f"{base}:{MIGRATIONS}/{name}"), encoding="utf-8")
            apply(Path(tmp) / name)
        conn.execute(GRANTS.read_text(encoding="utf-8"))
        seed_load(url, LoadSpec(scale))
        timings = time_migrations([REPO / p for p in added], apply)
    text = report(timings, limit, scale)
    print(text)
    bad = slow(timings, limit)
    for n, s in bad:
        print(f"::error::{n} took {s:.1f} s, over the {limit:.0f} s limit; split it or batch the backfill", file=sys.stderr)
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("lint")
    a.add_argument("--base", default="origin/main")
    a.add_argument("--json", action="store_true")
    b = sub.add_parser("time")
    b.add_argument("--base", default="origin/main")
    b.add_argument("--database-url", required=True, help="a throwaway database; it is filled with the load seed")
    b.add_argument("--scale", type=float, default=0.1)
    b.add_argument("--limit", type=float, default=LIMIT_SECONDS)
    ns = ap.parse_args(argv)
    if ns.cmd == "time":
        return run_time(ns.base, ns.database_url, ns.scale, ns.limit)
    findings = lint(ns.base)
    if ns.json:
        print(json.dumps([f.__dict__ for f in findings], indent=1))
    for f in findings:
        print(f"::error file={MIGRATIONS}/{f.file}::{f.code}: {f.message}" if not ns.json else f)
    if not findings:
        print("migration lint: every new migration is backwards-compatible for one release")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
