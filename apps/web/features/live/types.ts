/** Shapes of GET /lines/{id}/live (services/api/src/api/routes/live.py).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

export type LiveState = "running" | "stopped" | "faulted" | "idle" | "unknown";

export interface LivePoint { ts: string; value: number }

export interface LiveParameter {
  id: string;
  name: string;
  unit: string | null;
  status: string;
  lsl: number | null;
  usl: number | null;
  last_value: number | null;
  last_ts: string | null;
  values: LivePoint[];
}

export interface LiveMachine {
  id: string;
  name: string;
  href: string;
  state: LiveState;
  state_label: string;
  since: string | null;
  duration_seconds: number | null;
  reason_code: string | null;
  reason_text: string | null;
  source: "opcua" | "mqtt" | null;
  last_seen: string | null;
  stale: boolean;
  running_pct_today: number | null;
  downtime_minutes_today: number | null;
  stops_today: number;
  parameters: LiveParameter[];
  /** brief 363: the state is still on its way from the collector */
  not_known?: boolean;
}

export interface LiveCounts { running: number; stopped: number; faulted: number; idle: number; unknown: number }

export interface LineLive {
  line: { id: string; name: string };
  as_of: string;
  day_start: string;
  refresh_seconds: number;
  live_connected: boolean;
  counts: LiveCounts;
  running_basis: string;
  machines: LiveMachine[];
}
