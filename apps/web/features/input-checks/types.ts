/**
 * Input checks (brief 153). These mirror the pydantic models in services/api/src/api/routes/input_checks.py.
 * Swap them for `components["schemas"]["InputChecks…"]` from lib/api/schema.d.ts once main.py registers the router
 * and contracts/openapi.json is regenerated.
 */
export type InputCheckRule =
  | "stop_too_long" | "stop_overlap" | "stop_other_line" | "reading_outlier" | "reading_physical"
  | "count_above_rated" | "end_before_start";
export type InputCheckRecordKind = "stop" | "count" | "reading" | "work_order";
export type InputCheckImportKind = "mes" | "work_orders" | "process";
export type InputCheckDecisionName = "keep" | "fix" | "exclude";

export interface InputChecksFlag {
  ref: string;
  kind: "stop" | "reading" | "count";
  rule: InputCheckRule;
  rule_label: string;
  message: string;
  before_save: string;
  numbers: Record<string, unknown>;
  source: string;
}

export interface InputChecksStopIn { ref?: string; machine_id?: string | null; start: string; end?: string | null; minutes?: number | null }
export interface InputChecksReadingIn { ref?: string; parameter_id: string; ts: string; value: number }
export interface InputChecksCountIn {
  ref?: string; machine_id?: string | null; start: string; end: string; good: number; scrap?: number;
  ideal_cycle_seconds?: number | null;
}
export interface InputChecksRequest { stops?: InputChecksStopIn[]; readings?: InputChecksReadingIn[]; counts?: InputChecksCountIn[] }

export interface InputChecksResult {
  line_id: string;
  checked: number;
  flags: InputChecksFlag[];
  notes: string[];
  blocking: boolean;
  method: string;
}

export interface InputChecksDecision {
  id: string;
  record_kind: InputCheckRecordKind;
  record_id: string;
  decision: InputCheckDecisionName;
  rules: string[];
  old_value: number | null;
  new_value: number | null;
  note: string | null;
  decided_at: string;
}

export interface InputChecksRow {
  record_kind: InputCheckRecordKind;
  record_id: string;
  source_row: number | null;
  label: string;
  value: number | null;
  value_unit: string;
  flags: InputChecksFlag[];
  decision: InputChecksDecision | null;
}

export interface InputChecksDecisionCounts { undecided: number; keep: number; fix: number; exclude: number }

export interface InputChecksImport {
  kind: InputCheckImportKind;
  import_id: string;
  filename: string;
  detail: string;
  line_id: string;
  line: string;
  checked: number;
  flagged: number;
  rows: InputChecksRow[];
  truncated: boolean;
  decisions: InputChecksDecisionCounts;
  notes: string[];
  method: string;
}

export interface InputChecksImportItem {
  kind: InputCheckImportKind;
  import_id: string;
  filename: string;
  detail: string;
  created_at: string;
  rows: number;
}

export interface InputChecksImportPage { items: InputChecksImportItem[]; next_cursor: string | null }

export interface InputChecksDecisionIn {
  record_kind: InputCheckRecordKind;
  record_id: string;
  decision: InputCheckDecisionName;
  value?: number | null;
  rules?: InputCheckRule[];
  note?: string | null;
  import_kind?: InputCheckImportKind | null;
  import_id?: string | null;
}
