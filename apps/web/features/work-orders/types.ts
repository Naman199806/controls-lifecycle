/**
 * Work-order API shapes. They mirror the pydantic models in services/api/src/api/routes/work_orders.py.
 * Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once main.py registers the
 * router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
import type { Reading } from "@/features/reading/notes";

export type WorkOrderFormat = "maximo" | "sap_pm" | "fiix" | "generic";
export type WorkOrderType = "corrective" | "preventive" | "inspection" | "other";
export type MatchStatus = "matched" | "unmatched" | "manual";

export interface RejectedRow { row: number; reason: string }

export interface WorkOrderPreview {
  detected_format: WorkOrderFormat | null;
  format: WorkOrderFormat;
  needs_mapping: boolean;
  headers: string[];
  column_map: Record<string, string>;
  fields: string[];
  required_fields: string[];
  rows: Record<string, string | number>[];
  total_rows: number;
  valid_rows: number;
  rejected: RejectedRow[];
  formats: { name: WorkOrderFormat; label: string }[];
  readings?: Reading[];
}

export interface WorkOrderImport {
  id: string;
  filename: string;
  format: WorkOrderFormat;
  total_rows: number;
  imported_rows: number;
  rejected_rows: number;
  matched_rows: number;
  unmatched_rows: number;
  rejected: RejectedRow[];
  created_at?: string | null;
}

export interface WorkOrder {
  id: string;
  external_id: string;
  opened_at: string;
  closed_at: string | null;
  asset_ref: string | null;
  part_ref: string | null;
  raw_part_ref: string | null;
  description: string | null;
  failure_code: string | null;
  downtime_minutes: number | null;
  type: WorkOrderType;
  is_failure: boolean;
  machine_id: string | null;
  device_id: string | null;
  match_status: MatchStatus;
  match_method: string | null;
  match_reason: string | null;
  source_file: string | null;
  source_format: string | null;
  source_row: number | null;
}

export interface WorkOrderPage { items: WorkOrder[]; next_cursor: string | null }

export interface ImportOptions {
  format: WorkOrderFormat | "auto";
  columnMap: Record<string, string>;
  /** Set only once a person picked; otherwise the whole column says. */
  dayFirst?: boolean;
  decimal?: "." | ",";
}
