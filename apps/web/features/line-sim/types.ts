/**
 * Line simulation API shapes. They mirror the pydantic models in services/api/src/api/routes/line_sim.py and
 * packages/rules/src/rules/line_sim.py. Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once
 * main.py registers the router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type CalibrationStatus = "calibrated" | "not_calibrated" | "no_data";
export type ChangeKind = "reduce_stop" | "cycle" | "buffer" | "add_machine" | "scrap";

export interface StopMode {
  reason_code: string | null;
  label: string;
  events_per_hour: number;
  mean_minutes: number;
  cv: number;
  observed_events: number;
  observed_minutes: number;
}

export interface Station {
  key: string;
  name: string;
  cycle_seconds: number;
  parallel: number;
  scrap_rate: number;
  stops: StopMode[];
  sources: Record<string, string>;
}

export interface ActualKpis {
  oee: number | null;
  availability: number | null;
  performance: number | null;
  quality: number | null;
  planned_production_minutes: number;
  good_count: number;
  total_count: number;
}

export interface LineModel {
  line_id: string | null;
  name: string;
  stations: Station[];
  buffers: number[];
  line_stops: StopMode[];
  ideal_cycle_seconds: number;
  planned_minutes_per_week: number;
  window: { start: string; end: string; days: number } | null;
  actual: ActualKpis | null;
  missing: string[];
}

export interface Stat { p10: number; p50: number; p90: number; mean: number }

export interface Calibration {
  status: CalibrationStatus;
  actual_oee: number | null;
  simulated_oee: Stat | null;
  deviation_points: number | null;
  tolerance_points: number;
  within_range: boolean | null;
  message: string;
  horizon_minutes: number | null;
  replications: number;
  seed: number;
  model_version: string;
  engine_version: string;
  source: string;
}

export interface LineModelOut {
  line_id: string;
  saved: boolean;
  version: number | null;
  model_version: string;
  model: LineModel;
  calibration_status: CalibrationStatus | null;
  calibration: Calibration | null;
  updated_at: string | null;
  engine_version: string;
  source: string;
}

export interface Change {
  kind: ChangeKind;
  station?: string | null;
  reason_code?: string | null;
  reduction?: number | null;
  target?: "frequency" | "duration";
  cycle_seconds?: number | null;
  buffer_index?: number | null;
  capacity?: number | null;
  count?: number;
  scrap_rate?: number | null;
  label?: string | null;
}

export interface StationStats {
  key: string;
  name: string;
  down: number;
  starved: number;
  blocked: number;
  active: number;
  bottleneck_share: number;
}

export interface SimResult {
  oee: Stat;
  throughput_per_hour: Stat;
  good_units: Stat;
  stations: StationStats[];
  bottleneck: { key: string; name: string; share: number };
  replicate_oee: number[];
  replicate_good: number[];
  horizon_minutes: number;
  replications: number;
  seed: number;
  model_version: string;
  engine_version: string;
  source: string;
}

export interface CompareResult {
  baseline: SimResult;
  scenario: SimResult;
  changes: Change[];
  delta_oee_points: Stat;
  delta_throughput_per_hour: Stat;
  recovered_minutes_per_week: Stat;
  bottleneck_shifted: boolean;
  summary: string;
  engine_version: string;
  source: string;
}

export interface SimRun {
  id: string;
  line_id: string;
  kind: "calibration" | "what_if";
  proposal_id: string | null;
  label: string | null;
  seed: number;
  replications: number;
  horizon_minutes: number;
  engine_version: string;
  model_version: string;
  line_model_version: number | null;
  summary: string | null;
  calibration_status: CalibrationStatus | null;
  warnings: string[];
  changes: Change[];
  result: CompareResult | null;
  calibration: Calibration | null;
  created_at: string;
  source: string;
}

export interface SimRunPage { items: SimRun[]; next_cursor: string | null }

export interface SimulateRequest {
  changes: Change[];
  proposal_id?: string | null;
  seed?: number;
  replications?: number;
  horizon_minutes?: number | null;
  label?: string | null;
}
