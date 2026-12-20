/** Offline sample for Admin › Ops status: fictional plants, times relative to now. Used only with no API configured. */
import type { OpsStatus, PublicStatus } from "./types";

const at = (s: number) => new Date(Date.now() - s * 1000).toISOString();

export const MOCK_OPS = (): OpsStatus => ({
  generated_at: at(0), status: "bad", sinks: ["log", "webhook"],
  sites: [
    { tenant_id: "t-b", tenant: "Sample Plant B", site: "Line 4", status: "down", version: "0.1.0", last_heartbeat: at(540), last_tag_time: at(545),
      data_age_s: 545, buffer_depth: 1200, buffer_capacity: 2_000_000, buffer_fraction: 0.0006, clock_offset_s: 0.4, alerts: ["site_silent"] },
    { tenant_id: "t-a", tenant: "Sample Plant A", site: "Line 2", status: "degraded", version: "0.1.0", last_heartbeat: at(20), last_tag_time: at(4),
      data_age_s: 4, buffer_depth: 1_300_000, buffer_capacity: 2_000_000, buffer_fraction: 0.65, clock_offset_s: 3.1, alerts: ["buffer_high", "clock_drift"] },
    { tenant_id: "t-a", tenant: "Sample Plant A", site: "Line 1", status: "up", version: "0.1.0", last_heartbeat: at(25), last_tag_time: at(3),
      data_age_s: 3, buffer_depth: 40, buffer_capacity: 2_000_000, buffer_fraction: 0.00002, clock_offset_s: 0.2, alerts: [] },
  ],
  slo: { window_days: 7, requests: 184_200, availability: 0.9987, availability_target: 0.995, availability_budget_left: 0.74, p95_seconds: 0.25,
    p95_over_range: false, p95_target_seconds: 0.5, latency_budget_left: 0.4, slow_share: 0.03 },
  alerts: [
    { key: "site_silent:t-b:Line 4", kind: "site_silent", severity: "page", tenant_id: "t-b", site: "Line 4", since: at(240),
      message: "Site Line 4 has sent no heartbeat for 9 min (collector stopped, PC off or no outbound HTTPS)." },
    { key: "buffer_high:t-a:Line 2", kind: "buffer_high", severity: "page", tenant_id: "t-a", site: "Line 2", since: at(300),
      message: "Site Line 2 buffer is 65% full (1300000 of 2000000 values): the uplink is not keeping up." },
    { key: "clock_drift:t-a:Line 2", kind: "clock_drift", severity: "warn", tenant_id: "t-a", site: "Line 2", since: at(300),
      message: "Site Line 2 clock is 3.1 s behind ours (limit 2 s)." },
  ],
  route_errors: [{ route: "/lines/{line_id}/trends", requests: 4200, client_errors: 3, server_errors: 11 }],
});

export const MOCK_PUBLIC = (tenantId: string): PublicStatus => ({
  status: tenantId === "down" ? "down" : tenantId === "degraded" ? "degraded" : "up", checked_at: at(0),
});
