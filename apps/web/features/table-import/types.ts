/** Bring any table shapes (brief 145), as services/api/src/api/routes/table_import.py returns them. The router is not
 *  in contracts/openapi.json until it is registered in api.main (see the PR's integration notes); these mirror its
 *  pydantic models (TableImport*) field for field. Replace with `components["schemas"]` once regenerated. */

import type { Reading } from "@/features/reading/notes";

export type TableTarget = "stops" | "work_orders" | "production";
export type ColumnOrigin = "saved" | "header" | "values" | "unplaced" | "ai" | "person";
export type SavedStatus = "none" | "reused" | "changed";
export type MachineStatus = "alias" | "auto" | "review" | "none";

export interface TableImportSheet { name: string | null; data_rows: number; header_rows: number[]; merged_header: boolean }
export interface TableImportFile {
  filename: string; file_type: string; layout: string | null; sheet: string | null; sheets: TableImportSheet[];
  unreadable_sheets: { name: string; why: string }[];
}
export interface TableImportField { name: string; label: string; help: string; required: boolean }
export interface TableImportColumn {
  index: number; header: string; field: string | null; origin: ColumnOrigin; reason: string; samples: string[];
  warnings: string[];
}
export interface TableImportSaved {
  status: SavedStatus; id: string | null; source_name: string | null; confirmed_at: string | null;
  added_headers: string[]; removed_headers: string[];
}
export interface TableImportReason { code: string; stage: "file" | "rules"; reason: string; count: number; rows: number[] }
export interface TableImportSummary {
  data_rows: number; imported: number; skipped: number; reasons: TableImportReason[]; notes_columns: string[];
  skipped_columns: string[];
}
export interface TableImportMachine { raw: string; machine: string | null; status: MachineStatus; score: number; rows: number }
export interface TableImportAi {
  status: "ok" | "not_configured" | "failed" | "nothing_to_place" | "not_asked"; label: string | null; message: string | null;
  dropped: { header: string; field: string; why: string }[];
}

export interface TableImportPreview {
  readings?: Reading[];
  line_id: string; line: string; source_name: string; file: TableImportFile; target: TableTarget; target_reason: string;
  targets: { name: TableTarget; label: string }[]; fields: TableImportField[]; columns: TableImportColumn[];
  saved: TableImportSaved; locale: string; date_order: "month_first" | "day_first"; date_order_reason: string;
  duration_units: Record<string, string>; missing: string[]; needs: string[]; ready: boolean; no_questions: boolean;
  preview_rows: Record<string, string | number | boolean | null>[]; summary: TableImportSummary;
  machines: TableImportMachine[]; ai: TableImportAi; method: string;
}

export interface TableImportResult {
  line_id: string; source_name: string; target: TableTarget; import_id: string; imported: number;
  matched_machines: number; incidents_created: number; machines_to_review: TableImportMachine[];
  summary: TableImportSummary; mapping_id: string | null; saved: "new" | "updated" | "reused" | "not_saved";
  used_saved_mapping: boolean;
}

/** What the person gives: a file or pasted text, plus the choices they made so far. */
export interface TableImportInput {
  file?: File | null;
  text?: string;
  sourceName: string;
  target?: TableTarget | null;
  sheet?: string | null;
  locale?: string | null;
  mapping?: Record<string, string> | null;
  idealCycleSeconds?: number | null;
  decimal?: "." | ",";
  dateOrder?: "month_first" | "day_first";
}
