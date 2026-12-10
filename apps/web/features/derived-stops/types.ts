/**
 * Stops found in work orders (brief 149). These mirror the pydantic models in
 * services/api/src/api/routes/derived_stops.py. Swap them for `components["schemas"]["DerivedStops…"]` from
 * lib/api/schema.d.ts once main.py registers the router and contracts/openapi.json is regenerated.
 */
export type DurationMethod = "downtime_field" | "started_completed" | "opened_completed_capped" | "no_end";

export interface DerivedStopsReason { rule: string; text: string; for_breakdown: boolean }

export interface DerivedStopsOrder {
  work_order_id: string;
  asset: string | null;
  source_row: number | null;
  is_breakdown: boolean;
  reasons: DerivedStopsReason[];
}

export interface DerivedStopsStop {
  ref: string;
  machine: string;
  start: string;
  end: string | null;
  minutes: number | null;
  fault_code: string | null;
  duration_method: DurationMethod;
  capped: boolean;
  work_orders: string[];
  methods: DurationMethod[];
  reasons: DerivedStopsReason[];
  notes: string[];
}

export interface DerivedStopsFound {
  label: string;
  not_a_stop_log: string;
  method_version: string;
  method_doc: string;
  method_labels: Record<string, string>;
  format: string;
  file_sha256: string;
  cap_minutes: number;
  line_checked: boolean;
  work_orders: number;
  breakdown_orders: number;
  method_counts: Record<string, number>;
  stops: DerivedStopsStop[];
  considered: DerivedStopsOrder[];
  considered_truncated: boolean;
  rejected: { row: number; reason: string }[];
}

export interface DerivedStopsImpactStop {
  ref: string; machine: string; start: string; end: string | null; fault_code: string | null;
}

export interface DerivedStopsConfirmed {
  label: string;
  not_a_stop_log: string;
  method_version: string;
  method_note: string;
  reviewed_by: string;
  reviewed_at: string;
  file_sha256: string;
  included: DerivedStopsStop[];
  excluded_refs: string[];
  unknown_refs: string[];
  impact_stops: DerivedStopsImpactStop[];
  stored: boolean;
  storage_note: string;
}

export interface DerivedStopsOptions {
  lineAssets: string[];
  capMinutes: number;
}
