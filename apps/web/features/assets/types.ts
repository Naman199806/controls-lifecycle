/**
 * Asset register API shapes. They mirror the pydantic models in services/api/src/api/routes/assets.py.
 * Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once main.py registers the
 * router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type AssetFormat = "maximo" | "sap_pm" | "fiix" | "generic";
export type AiStatus = "not_needed" | "done" | "partial" | "skipped" | "not_configured" | "failed";

export interface RejectedRow { row: number; reason: string }

export interface PlannedRow {
  row: number;
  external_id: string;
  name: string;
  line: string | null;
  manufacturer: string | null;
  model: string | null;
  category: string;
  category_reason: string;
  clean: boolean;
  review_reasons: string[];
}

export interface AssetPreview {
  detected_format: AssetFormat | null;
  format: AssetFormat;
  needs_mapping: boolean;
  headers: string[];
  column_map: Record<string, string>;
  fields: string[];
  required_fields: string[];
  rows: Record<string, string | number>[];
  total_rows: number;
  valid_rows: number;
  rejected: RejectedRow[];
  clean_rows: number;
  needs_review_rows: number;
  lines: string[];
  categories: Record<string, number>;
  planned: PlannedRow[];
  formats: { name: AssetFormat; label: string }[];
  device_rows?: { row: number; external_id: string; name: string; location: string | null; model: string | null; suggested_parent: string | null }[];
  machine_rows?: string[][];
}

export interface AssetImport {
  id: string;
  filename: string;
  format: AssetFormat;
  plant_id: string | null;
  total_rows: number;
  imported_rows: number;
  rejected_rows: number;
  machines_created: number;
  machines_updated: number;
  lines_created: number;
  clean_rows: number;
  needs_review_rows: number;
  proposals: number;
  ai_status: AiStatus;
  rejected: RejectedRow[];
  created_at?: string | null;
  devices_added?: number;
}

export interface AssetMachine {
  id: string;
  name: string;
  line_id: string;
  line_name: string | null;
  external_id: string | null;
  source_format: string | null;
  source_row: number | null;
  manufacturer: string | null;
  model: string | null;
  serial_number: string | null;
  category: string;
  criticality: number | null;
  install_year: number | null;
  location: string | null;
  parent_machine_id: string | null;
  import_id: string | null;
}

export interface AssetMachinePage { items: AssetMachine[]; next_cursor: string | null }

export interface ProposalEvidence { id: string; kind: string; locator: Record<string, unknown>; excerpt?: string | null }

export interface AssetProposal {
  id: string;
  source_kind: string;
  target_table: string;
  target_id?: string | null;
  status: string;
  confidence: number;
  model?: string | null;
  payload: {
    manufacturer?: string | null;
    model?: string | null;
    category?: string;
    notes?: string | null;
    warnings?: string[];
    machine_id?: string;
    external_id?: string;
    import_id?: string;
  };
  evidence: ProposalEvidence[];
  created_at?: string | null;
}

export interface AssetProposalPage { items: AssetProposal[]; next_cursor: string | null }

export interface AcceptResult { machine: AssetMachine; proposal: AssetProposal }

export interface ImportOptions {
  format: AssetFormat | "auto";
  columnMap: Record<string, string>;
  plantId: string;        // "" = the "Asset register" plant
  normalize: boolean;     // offer messy rows to AI (proposals only)
}
