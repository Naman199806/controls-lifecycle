/** Day-one report shapes (brief 118), as services/api/src/api/routes/day_one.py returns them. The router is not in
 *  contracts/openapi.json until it is registered in api.main (see the PR's integration notes); these mirror its
 *  pydantic models field for field. Replace with `components["schemas"]` once regenerated. */

export type MatchStatus = "alias" | "auto" | "review" | "none";
export type FaultBasis = "failure_code" | "fault_code_in_text" | "failure_code_map" | "description";

export interface Candidate { machine_id: string; machine: string; score: number }
export interface NameMatch {
  raw: string; normalised: string; status: MatchStatus; machine_id: string | null; machine: string | null; score: number;
  candidates: Candidate[]; rows: number; impact_hours: number; impact_cost: number;
}

export interface DayOnePart {
  device_id: string; machine_id: string; machine: string; device_name: string; catalog_number: string;
  lifecycle_status: "discontinued" | "end_of_life"; lifecycle_source: string | null; spares_on_shelf: number | null;
  evidence: string[]; spare_evidence: string[];
}

export interface DayOneFault {
  machine_id: string | null; machine: string; fault: string; label: string; basis: FaultBasis; occurrences: number;
  hours_lost: number; cost: number; without_downtime: number; first_opened: string; last_opened: string; parts: string[];
  suggested_code: string | null; evidence: string[];
}

export interface Suggestion {
  id: string | null; pattern: string; code: string; label: string; occurrences: number; machines: string[]; evidence: string[];
}

export interface FileSummary {
  filename: string; file_type: "csv" | "xlsx"; sheet: string | null; header_row: number; columns: Record<string, string>;
  missing_fields: string[]; rows_used: number; rows_left_out: number; junk_rows: number; duplicate_rows: number;
  merged_cells: number; rows_read?: number; date_order?: string; date_rules?: Record<string, number>;
  downtime_unit?: string | null; downtime_rules?: Record<string, number>; type_rule_rows?: number;
  unknown_qty?: number; loose_matches?: number;
}

export interface DayOneIssue { file: string; kind: "work_orders" | "spares"; row: number; field: string; problem: string; kept: boolean }

export interface DayOne {
  line_id: string; line: string; plant: string; as_of: string; cost_per_hour: number; cost_source: string;
  headline: { template_id: string; text: string };
  history: { first: string; days: number; enough: boolean; template_id: "short" | "full" | "none"; text: string } | null;
  parts: { checked: boolean; installed: number; no_spare: number | null; unknown: number; rows: DayOnePart[]; no_spare_evidence: string[] };
  faults: { window_days: number; since: string; until: string; failures: number; rows: DayOneFault[]; total_hours: number; total_cost: number };
  machines_applied: NameMatch[]; machines_review: NameMatch[]; suggestions: Suggestion[];
  more_data: { key: string; text: string }[];
  files: { work_orders: FileSummary | null; spares: FileSummary | null };
  issues: DayOneIssue[]; issues_total: number; missing: string[]; labels: Record<string, string>; method: string[];
  method_version: string;
}

export interface AliasIn { raw_name: string; machine_id: string }
export interface Alias { id: string; line_id: string; machine_id: string; machine: string; raw_name: string; normalised: string;
  confirmed_by: string | null; created_at: string }
export interface FailureCode { id: string; pattern: string; code: string; label: string | null; source: "suggested" | "confirmed";
  occurrences: number; evidence_ids: string[]; created_at: string; confirmed_by: string | null; confirmed_at: string | null }
