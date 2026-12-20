#!/usr/bin/env python3
"""Backup and restore drill (brief 287): dump a database, restore it into a scratch database, prove it is the same.

    python deploy/restore_drill.py --source-url $STAGING_DATABASE_URL --scratch-admin-url postgresql://postgres:pw@localhost:5432/postgres
    python deploy/restore_drill.py ... --dump-dir backups     # keep the dump file

Steps, each timed: snapshot the source (one consistent view: stats and dump come from the same transaction) -> pg_dump
(custom format, public schema) -> create scratch database ``restore_drill_<stamp>`` -> pg_restore -> row count and an
order-independent md5 checksum of every public table on both sides -> drop the scratch database.
Exit 0 only when every table matches. The source is only read (pg_dump and SELECT). It never restores into the source:
the scratch database must be a different server or a ``restore_drill_`` name, and the script refuses anything else.
Prints a markdown report (timings, tables, counts) for the runbook and the workflow summary. No row contents are printed.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

SCRATCH_PREFIX = "restore_drill_"
SHIM = Path(__file__).resolve().parents[1] / "infra" / "migrate" / "supabase_shim.sql"


def with_database(url: str, name: str) -> str:
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, "/" + name, p.query, ""))


def db_name(url: str) -> str:
    return urlsplit(url).path.lstrip("/")


def check_safe(source_url: str, scratch_admin_url: str, scratch_name: str) -> None:
    if not scratch_name.startswith(SCRATCH_PREFIX):
        raise SystemExit(f"refusing: scratch database name must start with {SCRATCH_PREFIX}")
    s, a = urlsplit(source_url), urlsplit(scratch_admin_url)
    if (s.hostname, s.port or 5432) == (a.hostname, a.port or 5432) and db_name(source_url) == scratch_name:
        raise SystemExit("refusing: the scratch database is the source")


def table_stats(conn) -> dict[str, dict]:
    """Row count and order-independent checksum for every ordinary table in public (the migration log is included)."""
    out: dict[str, dict] = {}
    tables = [r[0] for r in conn.execute(
        "select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'public' and c.relkind in ('r', 'p') and not c.relispartition order by 1")]
    for t in tables:
        q = f'select count(*), coalesce(md5(string_agg(h, \'\' order by h)), \'\') from (select md5(x::text) as h from public."{t}" x) s'
        n, digest = conn.execute(q).fetchone()
        out[t] = {"rows": n, "md5": digest}
    return out


def compare(src: dict[str, dict], dst: dict[str, dict]) -> list[str]:
    problems = []
    for t in sorted(set(src) | set(dst)):
        if t not in dst:
            problems.append(f"{t}: missing after restore")
        elif t not in src:
            problems.append(f"{t}: appeared from nowhere")
        elif src[t]["rows"] != dst[t]["rows"]:
            problems.append(f"{t}: rows {src[t]['rows']} -> {dst[t]['rows']}")
        elif src[t]["md5"] != dst[t]["md5"]:
            problems.append(f"{t}: same row count, different contents (checksum)")
    return problems


def report(timings: dict[str, float], src: dict, dst: dict, problems: list[str], dump_bytes: int) -> str:
    rows = "\n".join(f"| {t} | {src[t]['rows']} | {dst.get(t, {}).get('rows', '-')} | {'ok' if not any(p.startswith(t + ':') for p in problems) else 'MISMATCH'} |" for t in src
                     if src[t]["rows"] or any(p.startswith(t + ":") for p in problems))
    empty = sum(1 for v in src.values() if not v["rows"])
    steps = "\n".join(f"| {k} | {v:.1f} s |" for k, v in timings.items())
    verdict = "PASS: every table matches (row count and checksum)" if not problems else "FAIL:\n" + "\n".join(f"- {p}" for p in problems)
    total = sum(v for k, v in timings.items() if k != "total")
    return (f"### Restore drill {datetime.now(timezone.utc):%Y-%m-%d %H:%MZ}\n\n{verdict}\n\n"
            f"Dump size: {dump_bytes / 1_048_576:.1f} MB, {len(src)} tables ({empty} empty, not listed), {sum(v['rows'] for v in src.values())} rows. Total {total:.1f} s.\n\n"
            f"| step | time |\n|---|---|\n{steps}\n\n| table | source rows | restored rows | |\n|---|---|---|---|\n{rows}\n")


@contextmanager
def timed(timings: dict[str, float], name: str):
    t0 = time.perf_counter()
    try:
        yield
    finally:
        timings[name] = time.perf_counter() - t0


def run(source_url: str, scratch_admin_url: str, dump_dir: Path | None, scratch_name: str | None = None) -> tuple[int, str]:
    import psycopg

    scratch_name = scratch_name or f"{SCRATCH_PREFIX}{datetime.now(timezone.utc):%Y%m%d%H%M%S}"
    check_safe(source_url, scratch_admin_url, scratch_name)
    for tool in ("pg_dump", "pg_restore"):
        if not shutil.which(tool):
            raise SystemExit(f"{tool} not found on PATH (install the postgresql client)")
    timings: dict[str, float] = {}
    scratch_url = with_database(scratch_admin_url, scratch_name)
    tmp = tempfile.mkdtemp(prefix="restore-drill-") if dump_dir is None else str(dump_dir)
    Path(tmp).mkdir(parents=True, exist_ok=True)
    dump = Path(tmp) / f"{scratch_name}.dump"
    try:
        with timed(timings, "snapshot + dump"):
            with psycopg.connect(source_url) as src_conn:
                src_conn.execute("begin isolation level repeatable read, read only")
                snap = src_conn.execute("select pg_export_snapshot()").fetchone()[0]
                src_stats = table_stats(src_conn)
                has_auth = src_conn.execute("select to_regclass('auth.users') is not null").fetchone()[0]
                user_ids = [r[0] for r in src_conn.execute("select id from auth.users")] if has_auth else []
                subprocess.run(["pg_dump", "--format=custom", "--schema=public", "--no-owner", "--no-privileges",
                                f"--snapshot={snap}", "--file", str(dump), source_url], check=True, capture_output=True)
                src_conn.rollback()
        with psycopg.connect(scratch_admin_url, autocommit=True) as admin:
            with timed(timings, "create scratch database"):
                admin.execute(f'create database "{scratch_name}"')
            try:
                with psycopg.connect(scratch_url, autocommit=True) as s:
                    # public tables point at auth.users: give the scratch copy the same stand-in the local stack uses, with the
                    # source's user ids (the auth schema itself belongs to Supabase and is not part of our backup)
                    s.execute(SHIM.read_text(encoding="utf-8"))
                    with s.cursor() as cur:
                        cur.executemany("insert into auth.users (id) values (%s) on conflict do nothing", [(i,) for i in user_ids])
                    for ext in ("vector", "pgcrypto"):
                        try:
                            s.execute(f'create extension if not exists "{ext}"')
                        except psycopg.Error:
                            pass
                with timed(timings, "pg_restore"):
                    toc = subprocess.run(["pg_restore", "--list", str(dump)], check=True, capture_output=True, text=True).stdout
                    keep = Path(tmp) / "restore.list"  # a new database already has schema public: skip the dump's CREATE SCHEMA
                    keep.write_text("\n".join(ln for ln in toc.splitlines() if " SCHEMA - public " not in ln), encoding="utf-8")
                    r = subprocess.run(["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", "--use-list", str(keep),
                                        "--dbname", scratch_url, str(dump)], capture_output=True, text=True)
                    if r.returncode:
                        raise RuntimeError(f"pg_restore failed: {r.stderr.strip().splitlines()[-1] if r.stderr.strip() else r.returncode}")
                with timed(timings, "compare counts + checksums"):
                    with psycopg.connect(scratch_url) as d:
                        dst_stats = table_stats(d)
                problems = compare(src_stats, dst_stats)
            finally:
                with timed(timings, "drop scratch database"):
                    admin.execute(f'drop database if exists "{scratch_name}" with (force)')
        size = dump.stat().st_size
        return (1 if problems else 0), report(timings, src_stats, dst_stats, problems, size)
    finally:
        if dump_dir is None:
            shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source-url", required=True, help="database to back up (read only)")
    ap.add_argument("--scratch-admin-url", required=True, help="a server where a scratch database may be created and dropped")
    ap.add_argument("--dump-dir", type=Path, help="keep the dump file here (default: a temp dir, deleted)")
    ap.add_argument("--json-out", type=Path)
    ns = ap.parse_args(argv)
    code, text = run(ns.source_url, ns.scratch_admin_url, ns.dump_dir)
    print(text)
    if ns.json_out:
        ns.json_out.write_text(json.dumps({"ok": code == 0, "report": text}), encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
