/** Brief 279: the shapes `GET /admin/health` returns (generated types: contracts/openapi.json). */
export type Level = "ok" | "warn" | "bad" | "unknown";
export type Part = { status: Level; line: string };
export type SlowPage = { route: string; kind: "api" | "web"; p95_ms: number; samples: number; slow: boolean };
export type TenantHealth = {
  tenant_id: string; name: string; status: "ok" | "warn" | "bad";
  parts: Record<"connections" | "collector" | "errors" | "pages" | "retention", Part>;
  retention: { raw_days: number | null; oldest_reading: string | null; default_rows: number };
  connections: { on: number; fresh: number; stale: number; down: number; newest_seen: string | null };
  collector_last_seen: string | null; requests: number; error_rate: number; slowest: SlowPage[]; error_reports: number;
};
export type ErrorGroup = {
  fingerprint: string; source: "api" | "web"; error_type: string; route: string; message: string; code: string | null;
  count: number; first_seen: string; last_seen: string; request_ids: string[]; tenant_count: number;
};
export type SyntheticRun = { at: string; ok: boolean; alerted: boolean; checks: { name: string; ok: boolean; detail: string; ms: number }[] };
export type AdminHealth = {
  generated_at: string; status: "ok" | "warn" | "bad"; error_total: number; errors: ErrorGroup[];
  synthetic: SyntheticRun[]; synthetic_stale: boolean; tenants: TenantHealth[];
};
