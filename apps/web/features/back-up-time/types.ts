/**
 * Expected back-up time (brief 152). These mirror the pydantic models in
 * services/api/src/api/routes/back_up_time.py. Swap them for `components["schemas"]["BackUpTime…"]` from
 * lib/api/schema.d.ts once main.py registers the router and contracts/openapi.json is regenerated.
 */
export type BackUpTimeSource = "stop_log" | "work_orders";
export type BackUpTimeBasis = "machine_fault" | "line_fault" | "machine_any_fault" | "none";

export interface BackUpTimeStop {
  ref: string;
  source: BackUpTimeSource;
  started_at: string;
  minutes: number;
  timing: string;
  machine_id: string | null;
  machine: string | null;
  fault_code: string | null;
  fixed_by: string | null;
  link: string | null;
  outlier: boolean;
}

export interface BackUpTimeTried { basis: BackUpTimeBasis; source: BackUpTimeSource; count: number }

export interface BackUpTimeEstimate {
  line_id: string;
  machine_id: string | null;
  machine: string | null;
  fault_code: string | null;
  incident_id?: string | null;
  at: string;
  basis: BackUpTimeBasis;
  basis_label: string;
  source: BackUpTimeSource | null;
  source_label: string | null;
  count: number;
  median_minutes: number | null;
  p25_minutes: number | null;
  p75_minutes: number | null;
  sentence: string;
  outliers: number;
  stops: BackUpTimeStop[];
  tried: BackUpTimeTried[];
  notes: string[];
  trust_label: string;
  source_cited: string;
  rule: string;
  method_version: string;
  method: string;
}

/** What to estimate: an incident (its machine, fault and start), or a stop described directly. */
export type BackUpTimeQuery =
  | { incidentId: string }
  | { lineId: string; machineId?: string | null; faultCode?: string | null; at?: string | null };
