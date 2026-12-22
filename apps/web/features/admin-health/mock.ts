/** Offline sample for Admin › Health: fictional plants, times relative to now. Used only with no API configured. */
import type { AdminHealth } from "./types";

const min = 60_000;
const at = (m: number) => new Date(Date.now() - m * min).toISOString();
const quiet = { requests: 240, error_rate: 0, error_reports: 0, slowest: [{ route: "/lines/:id", kind: "web" as const, p95_ms: 900, samples: 12, slow: false }] };

export const MOCK_HEALTH = (): AdminHealth => ({
  generated_at: at(0), status: "bad", error_total: 4,
  errors: [{
    fingerprint: "3fc95e1d8887", source: "web", error_type: "TypeError", route: "/lines/:id/trends", message: "Cannot read properties of null (reading 'points')",
    code: null, count: 3, first_seen: at(90), last_seen: at(12), request_ids: ["0198f2a4-7c3e-7b1a-8f00-1234567890ab"], tenant_count: 1,
  }],
  synthetic: [{ at: at(3), ok: true, alerted: false, checks: [{ name: "Sign in", ok: true, detail: "Signed in", ms: 310 }] }],
  synthetic_stale: false,
  tenants: [
    { tenant_id: "t-b", name: "Sample Plant B", status: "bad", ...quiet, error_reports: 3, error_rate: 0.12,
      parts: { connections: { status: "bad", line: "1 of 2 connections down (no data for over an hour)." },
        collector: { status: "bad", line: "Collector offline: nothing received for over 30 minutes." },
        errors: { status: "bad", line: "12% of 240 requests failed." }, pages: { status: "ok", line: "Pages are quick." },
        retention: { status: "bad", line: "Retention is behind: oldest raw reading is 41 days old; the setting is 30 days. 12 rows in the default partition." } },
      retention: { raw_days: 30, oldest_reading: at(41 * 1440 + 60), default_rows: 12 },
      connections: { on: 2, fresh: 1, stale: 0, down: 1, newest_seen: at(120) }, collector_last_seen: at(180) },
    { tenant_id: "t-a", name: "Sample Plant A", status: "ok", ...quiet,
      parts: { connections: { status: "ok", line: "All 3 connections fresh." }, collector: { status: "ok", line: "Collector reporting." },
        errors: { status: "ok", line: "No errors reported." }, pages: { status: "ok", line: "Pages are quick." },
        retention: { status: "ok", line: "Oldest raw reading is 29 days old; the setting is 30 days." } },
      retention: { raw_days: 30, oldest_reading: at(29 * 1440 + 60), default_rows: 0 },
      connections: { on: 3, fresh: 3, stale: 0, down: 0, newest_seen: at(1) }, collector_last_seen: at(2) },
  ],
});
