/** Engineering library, FMEA, DOE and machine knowledge shapes, as services/api/src/api/routes/library.py returns them
 *  (brief 106). The router is not in contracts/openapi.json until it is registered in api.main (see the PR's
 *  integration notes); these mirror its pydantic models field for field. */

export type LibraryKind = "maintenance" | "design" | "fixture" | "drawing" | "fmea" | "doe" | "procedure" | "other";
export type RevStatus = "draft" | "released" | "superseded";
export type Section = "overview" | "known_issues" | "settings" | "tips" | "contacts";
export type FmeaType = "pfmea" | "dfmea" | "efmea";
export type Ap = "H" | "M" | "L";
export type Goal = "maximize" | "minimize" | "target";

export interface Revision {
  id: string; item_id: string; label: string; filename: string | null; media_type: string | null;
  size_bytes: number | null; sha256: string | null; has_body: boolean; change_note: string | null; status: RevStatus;
  approver_name: string | null; released_by: string | null; released_at: string | null; superseded_at: string | null;
  created_at: string; previewable: boolean; file_path: string | null;
}

export interface LibraryItem {
  id: string; scope: "line" | "machine"; line_id: string; line_name: string | null; machine_id: string | null;
  machine_name: string | null; kind: LibraryKind; kind_label: string; title: string; description: string | null;
  tags: string[]; rev_scheme: "letter" | "number"; cad_part_id: string | null; current_revision_id: string | null;
  current_label: string | null; latest_revision_id: string | null; latest_label: string | null;
  latest_status: RevStatus | null; revision_count: number; created_at: string; updated_at: string; href: string;
  revisions?: Revision[] | null;
}
export interface ItemList { items: LibraryItem[]; next_cursor: string | null }

export interface CompareOut {
  item_id: string; a: Revision; b: Revision; changes: { field: string; a: string | null; b: string | null }[];
  same_file: boolean; side_by_side: boolean;
}

export interface CadLink { id: string; title: string; status: string; machine_id: string | null; href: string; library_item_id: string | null }
export interface Designs { items: LibraryItem[]; cad_parts: CadLink[] }

export interface FmeaRow {
  item: string; function: string; failure_mode: string; effect: string; severity: number | null; cause: string;
  prevention_control: string; occurrence: number | null; detection_control: string; detection: number | null;
  actions: string; owner: string; due: string; justification: string;
}
export interface RowScore { rpn: number | null; action_priority: Ap | null; complete: boolean }
export interface FmeaIssue { code: string; field: string; message: string; blocking: boolean; row: number | null }
export interface FmeaRowOut { row: FmeaRow; score: RowScore; issues: FmeaIssue[]; source_pfmea_item_id: string | null }
export interface DocumentCheck { ok: boolean; issues: FmeaIssue[]; counts: Record<string, number>; policy_version: string; source: string }
export interface FmeaHistory { id: string; revision: string; status: RevStatus; change_note: string | null; approver_name: string | null; released_at: string | null; created_at: string }
export interface Fmea {
  id: string; family_id: string; line_id: string; machine_id: string | null; machine_name: string | null; type: FmeaType;
  type_label: string; item_label: string; title: string; revision: string; status: RevStatus; change_note: string | null;
  approver_name: string | null; released_at: string | null; created_at: string; updated_at: string; row_count: number;
  rows: FmeaRowOut[] | null; check: DocumentCheck | null; history: FmeaHistory[] | null; href: string; xlsx_path: string;
}
export interface FmeaList { items: Fmea[]; next_cursor: string | null }
export interface FmeaImport { fmea: Fmea; header_row: number; imported: number; skipped: number; mapped: Record<string, string>; unmapped: string[]; warnings: string[] }
export interface PfmeaSuggestion { pfmea_item_id: string; status: string; machine_name: string | null; fault_code: string | null; row: FmeaRow; score: RowScore; already_added: boolean }
export interface PfmeaSuggestionList { items: PfmeaSuggestion[]; note: string }

export interface Factor { name: string; low: number; high: number; unit: string; parameter_id?: string | null }
export interface ResponseDef { name: string; unit: string; goal: Goal; target: number | null }
export interface Run { std_order: number; run_order: number; coded: number[]; actual: Record<string, number> }
export interface Design {
  factors: Factor[]; letters: string[]; fraction: number; generators: string[]; defining_relation: string[];
  resolution: number | null; runs_count: number; seed: number; runs: Run[]; policy_version: string; source: string;
}
export interface Effect {
  term: string; label: string; effect: number; coefficient: number; sum_sq: number; pct_contribution: number;
  aliases: string[]; t_value: number | null; f_value: number | null; p_value: number | null; significant: boolean;
}
export interface ParetoBar { term: string; label: string; abs_effect: number; pct: number; cumulative_pct: number; significant: boolean }
export interface Recommendation { coded: Record<string, number>; actual: Record<string, number>; predicted: number; terms_used: string[]; free_factors: string[]; supported: boolean; note: string }
export interface Analysis {
  goal: Goal; target: number | null; alpha: number; method: "anova" | "lenth" | "none"; replicates: number;
  observations: number; grand_mean: number; total_ss: number; error_ss: number | null; error_df: number | null;
  pse: number | null; margin_of_error: number | null; effects: Effect[]; pareto: ParetoBar[];
  recommended: Recommendation; notes: string[]; policy_version: string; source: string;
}
export type Results = Record<string, Record<string, (number | null)[]>>;
export interface DoeStudy {
  id: string; line_id: string; machine_id: string | null; machine_name: string | null; title: string;
  objective: string | null; factors: Factor[]; responses: ResponseDef[]; design: Design; results: Results;
  analysis: Record<string, Analysis>; analysis_errors: Record<string, string>; status: "designed" | "running" | "analysed";
  created_at: string; updated_at: string; href: string; runsheet_path: string; pdf_path: string; process_href: string | null;
}
export interface DoeList { items: DoeStudy[]; next_cursor: string | null }

export interface SectionNote {
  section: Section; title: string; body: string; version: number; note: string | null; restored_from: number | null;
  suggestion_id: string | null; edited_by: string | null; edited_at: string | null;
}
export interface Cite { kind: "incident" | "report" | "work_order"; id: string; label: string; href: string | null }
export interface KnowledgeSuggestion {
  id: string; section: Section; text: string; cites: Cite[]; status: "proposed" | "accepted" | "rejected";
  accepted_text: string | null; model: string | null; label: string; created_at: string; decided_at: string | null;
}
export interface Knowledge {
  machine_id: string; machine_name: string; line_id: string | null; sections: SectionNote[];
  suggestions: KnowledgeSuggestion[]; documents: LibraryItem[]; links: Record<string, string>; md_path: string; pdf_path: string;
}
export interface SuggestOut { ai_status: "ok" | "not_configured" | "failed" | "no_sources" | "skipped"; message: string | null; created: KnowledgeSuggestion[]; dropped: string[]; sources_seen: number }
export interface DecisionOut { suggestion: KnowledgeSuggestion; section: SectionNote | null }
