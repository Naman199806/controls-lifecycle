/** Shapes of the process API (services/api/src/api/routes/process.py).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

import type { Reading } from "@/features/reading/notes";

export type ProcessStatus = "in_control" | "drifting" | "out_of_spec" | "insufficient_data";

export interface ProcessParameter {
  id: string;
  machine_id: string;
  name: string;
  unit: string | null;
  target: number | null;
  lsl: number | null;
  usl: number | null;
  spec_source: "csv" | "manual" | null;
  spec_note: string | null;
  baseline_start: string | null;
  baseline_end: string | null;
  status: ProcessStatus;
  flag_count: number;
  event_count: number;
  cpk: number | null;
  center: number | null;
  ucl: number | null;
  lcl: number | null;
  sample_count: number;
  first_ts: string | null;
  last_ts: string | null;
  last_value: number | null;
  evaluated_at: string | null;
}

export interface ParameterPage { items: ProcessParameter[]; next_cursor: string | null }

export interface ProcessImportResult {
  readings?: Reading[];
  id: string;
  filename: string;
  layout: "wide" | "long";
  total_rows: number;
  imported_samples: number;
  rejected_rows: number;
  rejected: { row: number; column: string; reason: string }[];
  parameters: ProcessParameter[];
}

export interface SpecImportResult { applied: ProcessParameter[]; rejected: { row: number; reason: string }[] }

export interface ProcessEvent {
  id: string;
  parameter_id: string;
  parameter_name: string;
  unit: string | null;
  kind: "spc_rule" | "out_of_spec";
  rule_id: string;
  title: string;
  direction: string | null;
  start_ts: string;
  end_ts: string;
  sample_count: number;
  peak: number | null;
  limit_value: number | null;
  citation: string;
}

export interface EventPage { items: ProcessEvent[]; next_cursor: string | null }

export interface ChartPoint { ts: string; value: number; flagged: boolean }
export interface ChartFlag {
  rule_id: string; title: string; description: string; direction: string; start_index: number; end_index: number;
  start_ts: string; end_ts: string; sample_count: number; source: string;
}
export interface ChartSpecEvent {
  kind: "above_usl" | "below_lsl"; limit: number; start_ts: string; end_ts: string; sample_count: number; peak: number; source: string;
}

export interface ProcessChart {
  parameter: ProcessParameter;
  status: ProcessStatus;
  note: string;
  trust_label: string;
  total_samples: number;
  downsampled: boolean;
  points: ChartPoint[];
  limits: { center: number; sigma: number; ucl: number; lcl: number; method: string; source: string } | null;
  baseline: { start_ts: string | null; end_ts: string | null; n: number } | null;
  spec: { lsl: number | null; usl: number | null; target: number | null } | null;
  capability: { cp: number | null; cpk: number | null; pp: number | null; ppk: number | null; source: string } | null;
  flags: ChartFlag[];
  flags_truncated: number;
  spec_events: ChartSpecEvent[];
}

export interface ExplainResult { available: boolean; label: string; text: string | null; citations: string[]; reason: string | null }

export interface SpecInput { lsl: number | null; usl: number | null; target: number | null; unit?: string | null; note?: string | null }
