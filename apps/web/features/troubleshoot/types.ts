/** Shapes of the troubleshooting API (services/api/src/api/routes/troubleshoot.py).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

export type Likelihood = "high" | "medium" | "low";
export type SafetyKey = "loto" | "guards" | "high_voltage" | "stored_energy" | "read_only";
export type CitationKind = "manual" | "fault_code" | "machine" | "part" | "work_order" | "plc";
export type AiStatus = "used" | "not_needed" | "failed" | "unparsed" | "not_configured" | "ai_off";

export interface AnswerItem { text: string; sources: string[]; likelihood?: Likelihood | null }

export interface PartLine {
  catalog_number: string;
  description: string | null;
  manufacturer: string | null;
  lifecycle_status: string;
  lifecycle_source_url: string | null;
  qty_on_shelf: number | null;
  bins: string[];
  why: string;
  source: string;
}

export interface LastTime {
  work_order: string;
  opened_at: string | null;
  closed_at: string | null;
  description: string | null;
  failure_code: string | null;
  downtime_minutes: number | null;
  source: string;
}

/** `text` is the source language (English, OSHA/NFPA wording). `translation` sits beside it, never replaces it (brief 131). */
export interface SafetyLine { key: SafetyKey; text: string; source: string; translation?: string | null; translation_language?: string | null }

export interface Citation {
  id: string;
  kind: CitationKind;
  label: string;
  document_id?: string | null;
  page?: number | null;
  quote?: string | null;
  /** Translated gist of the quote (brief 131), always shown with `gist_label`; the quote itself stays as written. */
  gist?: string | null;
  gist_label?: string | null;
}

/** A place in the files that may answer, in their own words: found with or without AI (brief 355). */
export interface Found {
  source_id: string;
  kind: "manual" | "line_main" | "draft";
  label: string;
  quote: string;
  document_id?: string | null;
  page?: number | null;
}

export interface TroubleshootAnswer {
  machine_id: string;
  fault_code: string | null;
  question: string;
  refused: boolean;
  refusal: string | null;
  refusal_translated?: string | null;
  causes: AnswerItem[];
  checks: AnswerItem[];
  fix_steps: AnswerItem[];
  parts: PartLine[];
  last_time: LastTime[];
  safety: SafetyLine[];
  citations: Citation[];
  found?: Found[];
  /** Only when nothing answers: pages sharing some of the question. Never an answer (brief 356). */
  might_be?: Found[];
  not_covered: string | null;
  not_covered_translated?: string | null;
  language?: string;
  ai_status: AiStatus;
  label: string;
}

export interface FaultCode {
  id: string;
  code: string;
  meaning: string | null;
  causes: string[];
  remedy: string | null;
  document_id: string | null;
  manual: string | null;
  page: number;
  line: number | null;
  quote: string;
  origin: "rule" | "ai";
  shared_by_model: boolean;
}

export interface FaultCodeList { items: FaultCode[] }

export interface FaultProposal {
  id: string;
  status: "proposed" | "confirmed" | "rejected" | string;
  origin: "rule" | "ai";
  label: string;
  code: string;
  page: number;
  quote: string | null;
}

export interface FaultProposalPage { items: FaultProposal[]; next_cursor?: string | null }

export interface FaultJobResult {
  document_id: string;
  machine_id: string;
  filename: string | null;
  pages_read: number;
  tables: number;
  rule_rows: number;
  ai_rows: number;
  duplicates: number;
  ai_status: string;
}
