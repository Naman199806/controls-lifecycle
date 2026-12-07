#!/bin/sh
# One-shot migration runner for the compose stack (service `migrate`).
# Applies db/migrations/*.sql in filename order, each once, each in its own transaction,
# and records it in public.schema_migrations. Safe to re-run.
#
# Env: DATABASE_URL (required), MIGRATIONS_DIR (default /migrations),
#      SUPABASE_SHIM=1 to create the local auth/roles stand-in (never set for real Supabase).
# Staging uses `supabase db push` instead (see docs/runbooks/deploy.md).
set -eu

: "${DATABASE_URL:?DATABASE_URL is required}"
MIGRATIONS_DIR="${MIGRATIONS_DIR:-/migrations}"
HERE="$(cd "$(dirname "$0")" && pwd)"
PSQL="psql $DATABASE_URL -v ON_ERROR_STOP=1 -q -X"

log() { printf '{"event":"%s","file":"%s"}\n' "$1" "${2:-}"; }

if [ "${SUPABASE_SHIM:-0}" = "1" ]; then
  $PSQL -f "$HERE/supabase_shim.sql"
  log migrate.shim_applied supabase_shim.sql
fi

$PSQL -c "create table if not exists public.schema_migrations (
  filename text primary key,
  applied_at timestamptz not null default now()
);"

applied=0
for f in $(ls "$MIGRATIONS_DIR"/*.sql | sort); do
  name="$(basename "$f")"
  done_already="$($PSQL -At -c "select 1 from public.schema_migrations where filename = '$name'")"
  if [ "$done_already" = "1" ]; then
    log migrate.skip "$name"
    continue
  fi
  $PSQL --single-transaction \
    -f "$f" \
    -c "insert into public.schema_migrations (filename) values ('$name')"
  log migrate.applied "$name"
  applied=$((applied + 1))
done

if [ "${SUPABASE_SHIM:-0}" = "1" ]; then
  $PSQL -f "$HERE/grants.sql"
fi
log migrate.done "$applied"
