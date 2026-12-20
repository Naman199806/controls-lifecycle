/** Brief 291: the shapes `GET /admin/ops` and `GET /public/status/{tenant}` return (generated types: contracts/openapi.json). */
export type SiteStatus = "up" | "degraded" | "down";
export type Overall = "ok" | "warn" | "bad";
export type OpsSite = {
  tenant_id: string; tenant: string; site: string; status: SiteStatus; version: string;
  last_heartbeat: string; last_tag_time: string | null; data_age_s: number | null;
  buffer_depth: number; buffer_capacity: number; buffer_fraction: number; clock_offset_s: number | null; alerts: string[];
};
export type OpsSlo = {
  window_days: number; requests: number; availability: number | null; availability_target: number;
  availability_budget_left: number | null; p95_seconds: number | null; p95_over_range: boolean; p95_target_seconds: number;
  latency_budget_left: number | null; slow_share: number | null;
};
export type OpsAlert = {
  key: string; kind: string; severity: "page" | "warn"; message: string; tenant_id: string | null; site: string | null; since: string | null;
};
export type RouteErrors = { route: string; requests: number; client_errors: number; server_errors: number };
export type OpsStatus = {
  generated_at: string; status: Overall; sites: OpsSite[]; slo: OpsSlo; alerts: OpsAlert[]; route_errors: RouteErrors[]; sinks: string[];
};
export type PublicStatus = { status: SiteStatus; checked_at: string };
