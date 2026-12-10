/**
 * Job brief and job summary (brief 155). These mirror the pydantic models in
 * services/api/src/api/routes/job_notes.py. Swap them for `components["schemas"]["JobBrief…" | "JobSummary…"]` from
 * lib/api/schema.d.ts once main.py registers the router and contracts/openapi.json is regenerated.
 */
export type JobBriefSlot = "meaning" | "fixes" | "part" | "back_up" | "safety";
export type JobLanguage = "en" | "es";

export interface JobBriefRecord {
  ref: string;
  slot: JobBriefSlot;
  kind: string;
  title: string;
  href: string;
}

export interface JobBriefLine {
  slot: JobBriefSlot;
  slot_label: string;
  text: string;
  origin: "ai" | "rules";
  cites: string[];
  source_text?: string | null;
}

export interface JobBrief {
  stop_kind: "incident" | "work_order";
  stop_id: string;
  title: string;
  machine_name: string | null;
  fault_code: string | null;
  is_open: boolean;
  language: JobLanguage;
  label: string;
  rule: string;
  ai_status: "ok" | "not_configured" | "failed" | "no_records";
  message: string | null;
  lines: JobBriefLine[];
  records: JobBriefRecord[];
  dropped: string[];
}

export interface JobSummarySentence { text: string; cites: string[] }

export interface JobSummary {
  id: string;
  incident_id: string;
  status: "draft" | "confirmed" | "superseded";
  origin: "ai" | "rules";
  label: string;
  language: JobLanguage;
  draft_text: string;
  sentences: JobSummarySentence[];
  text: string | null;
  edited: boolean;
  confirmed_by_name: string | null;
  confirmed_at: string | null;
  filed: boolean;
  line_main_href: string | null;
  created_at: string;
}

export interface JobSummaryView {
  incident_id: string;
  stop_closed: boolean;
  summary: JobSummary | null;
}

export interface JobSummaryDraftResult {
  ai_status: "ok" | "not_configured" | "failed" | "no_events";
  message: string | null;
  dropped: string[];
  summary: JobSummary | null;
}

export interface JobSummaryConfirmBody { your_name: string; text?: string }
