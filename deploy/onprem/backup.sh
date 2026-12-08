#!/bin/sh
# Nightly backup for the on-site install: database dump + stored files, kept for KEEP_DAYS.
# Run from deploy/onprem on the server, e.g. cron:  15 2 * * *  cd /opt/racklore/deploy/onprem && ./backup.sh
# Copy ./backups to the plant's backup system (it is a plain directory).
set -eu

KEEP_DAYS="${KEEP_DAYS:-30}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p backups

# Database (custom format: restore with pg_restore, README.md "Restore")
docker compose exec -T postgres pg_dump -U racklore -d racklore -Fc -f "/backups/racklore-$STAMP.dump"

# Stored files (uploads, photos, manuals)
docker compose run --rm -T --no-deps -v "$(pwd)/backups:/backups" --entrypoint sh api \
  -c "tar -C /data -czf /backups/documents-$STAMP.tar.gz documents"

# Retention purge of audit rows older than each tenant's setting (never under one year)
docker compose exec -T postgres psql -U racklore -d racklore -v ON_ERROR_STOP=1 -q \
  -c "select audit_purge_expired(id) from tenant;"

find backups -name 'racklore-*.dump' -mtime +"$KEEP_DAYS" -delete
find backups -name 'documents-*.tar.gz' -mtime +"$KEEP_DAYS" -delete
printf '{"event":"backup.done","stamp":"%s"}\n' "$STAMP"
