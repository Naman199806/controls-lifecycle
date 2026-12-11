/**
 * KPI check API shapes (brief 161). They mirror the pydantic models in services/api/src/api/routes/kpi_check.py.
 * Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once main.py registers the router and
 * contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type KpiName = "availability" | "performance" | "quality" | "oee";

export interface KpiCheckValue {
  kpi: KpiName;
  plant: number | null;
  racklore: number | null;
  difference_points: number | null;
  within_tolerance: boolean | null;
}

export interface KpiCheckInputs {
  period_minutes: number;
  planned_downtime_minutes: number;
  planned_production_minutes: number;
  unplanned_downtime_minutes: number;
  run_minutes: number;
  total_count: number;
  good_count: number;
  scrap_count: number;
  ideal_output_minutes: number;
  periods: number;
}

export interface KpiCheckShift {
  key: string;
  label: string;
  start: string;
  end: string;
  values: KpiCheckValue[];
  misses: KpiName[];
  stops_logged: number;
  first_stop: string | null;
  last_stop_end: string | null;
  coverage_warning: string | null;
  ideal_cycle_basis: "rated" | "derived" | null;
  inputs: KpiCheckInputs;
  formula: Record<string, string>;
  warnings: string[];
  ref: string;
}

export interface KpiCheckTile {
  kpi: KpiName;
  label: string;
  compared: number;
  within: number;
  share_within: number | null;
  max_abs_difference_points: number | null;
  coverage_warnings: number;
}

export interface KpiCheck {
  line: { id: string; name: string };
  window: { start: string; end: string };
  has_plant_values: boolean;
  tolerance_points: number;
  normal_period_minutes: number | null;
  tiles: KpiCheckTile[];
  shifts: KpiCheckShift[];
  ideal_cycle_basis: "rated" | "derived" | "mixed" | "unknown";
  independence: { availability: string; performance: string; quality: string };
  notes: string[];
  data: { runs: number; events: number };
  source: string;
}
