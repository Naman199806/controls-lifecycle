"""Local Postgres for the load test: migrations + the Supabase shim, applied like infra/migrate.

    python -m tests.load.localdb --start            # pgserver (pip) on Windows/macOS/Linux, no Docker
    python -m tests.load.localdb --database-url postgresql://controls:controls@localhost:5432/controls

`make up` gives the same schema in Docker. With --start, a pgserver Postgres 16 + pgvector is
started under tests/load/out/pgdata and kept running after exit (stop it with --stop).
"""
from __future__ import annotations

import argparse
from pathlib import Path

import psycopg

REPO = Path(__file__).resolve().parents[2]
MIGRATIONS = REPO / "db" / "migrations"
SHIM = REPO / "infra" / "migrate" / "supabase_shim.sql"
GRANTS = REPO / "infra" / "migrate" / "grants.sql"
OUT = Path(__file__).resolve().parent / "out"
PGDATA = OUT / "pgdata"
PGCRYPTO = 'create extension if not exists "pgcrypto";'


def libpq_url(url: str) -> str:
    for prefix in ("postgresql+psycopg://", "postgresql+psycopg2://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix):]
    return url


def sqlalchemy_url(url: str) -> str:
    return "postgresql+psycopg://" + libpq_url(url)[len("postgresql://"):]


def migrate(url: str) -> list[str]:
    """Apply the shim, every pending migration (once each, recorded), then grants. Returns applied names."""
    applied: list[str] = []
    with psycopg.connect(libpq_url(url), autocommit=True) as conn:
        conn.execute(SHIM.read_text(encoding="utf-8"))
        conn.execute("create table if not exists public.schema_migrations "
                     "(filename text primary key, applied_at timestamptz not null default now())")
        done = {r[0] for r in conn.execute("select filename from public.schema_migrations")}
        has_pgcrypto = conn.execute(
            "select 1 from pg_available_extensions where name = 'pgcrypto'").fetchone() is not None
        for f in sorted(MIGRATIONS.glob("*.sql")):
            if f.name in done:
                continue
            sql = f.read_text(encoding="utf-8")
            if not has_pgcrypto:  # pgserver's bundle lacks it; gen_random_uuid() is core since PG13
                sql = sql.replace(PGCRYPTO, "")
            with conn.transaction():
                conn.execute(sql)
                conn.execute("insert into public.schema_migrations (filename) values (%s)", (f.name,))
            applied.append(f.name)
        conn.execute(GRANTS.read_text(encoding="utf-8"))
    return applied


def start_local() -> str:
    """Start (or reuse) a pgserver instance; returns its libpq URL."""
    import pgserver

    PGDATA.mkdir(parents=True, exist_ok=True)
    srv = pgserver.get_server(str(PGDATA), cleanup_mode=None)
    return srv.get_uri()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--start", action="store_true", help="start a local pgserver Postgres")
    g.add_argument("--database-url")
    g.add_argument("--stop", action="store_true")
    a = ap.parse_args(argv)
    if a.stop:
        import pgserver

        pgserver.get_server(str(PGDATA), cleanup_mode="stop").cleanup()
        return
    url = start_local() if a.start else a.database_url
    print("applied:", migrate(url) or "nothing new")
    print("DATABASE_URL=" + url)


if __name__ == "__main__":
    main()
