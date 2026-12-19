/** Sample answers for offline mode and browser specs (no API configured). Synthetic: no company, no data. */
import type { SelfCheck } from "./types";

export function mockSelfCheck(now = new Date()): SelfCheck {
  return {
    checked_at: now.toISOString(),
    overall: "unknown",
    checks: [
      { key: "tls", label: "TLS", status: "ok", detail: "This connection is encrypted (HTTPS).", proof: "deploy/onprem/Caddyfile; docs/security/encryption.md" },
      { key: "rls", label: "Row-level security on", status: "ok", detail: "On for all 120 company tables.", proof: "db/tests/test_migrations.py" },
      { key: "audit", label: "Audit trail on", status: "ok", detail: "Append-only; 42 entries in the last 30 days.", proof: "db/migrations/0035_audit.sql" },
      { key: "backups", label: "Backups recent", status: "unknown", detail: "Backups run at your hosting provider; set BACKUP_LAST_OK_FILE to show the last good backup here.", proof: "deploy/onprem/backup.sh" },
      { key: "collector", label: "Collector outbound-only", status: "ok", detail: "2 of 2 connection(s) reported in the last 24 h. The collector connects out only and listens on no port.", proof: "services/collector/tests/test_no_listener.py" },
    ],
  };
}
