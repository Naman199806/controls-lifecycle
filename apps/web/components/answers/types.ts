/** Shapes of the answer-accuracy API (services/api/src/api/routes/answer_feedback.py, brief 120).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

export type AnswerFeature = "troubleshoot" | "fault_trace" | "voice" | "chat" | "line_assistant" | "copilot";
export type CheckKind = "rung" | "manual" | "part" | "work_order" | "other";
export type CheckStatus = "verified" | "not_verified" | "not_checked";
export type Verdict = "right" | "wrong" | "partly";

/** A citation as the feature returned it; the server reads ids like manual:<doc>:p<n>, part:<catalog>,
 *  plc:<program>/<routine> and fault-trace strings like "MainProgram/Faults rung 12". */
export interface RawCitation {
  id?: string | null;
  kind?: string | null;
  label?: string | null;
  citation?: string | null;
  document_id?: string | null;
  page?: number | null;
  quote?: string | null;
  program?: string | null;
  routine?: string | null;
  number?: number | null;
  catalog_number?: string | null;
  qty?: number | null;
}

export interface OpenTarget {
  kind: string;
  program?: string | null;
  routine?: string | null;
  number?: number | null;
  document_id?: string | null;
  page?: number | null;
  catalog_number?: string | null;
  bins: string[];
  work_order?: string | null;
}

export interface CheckResult {
  citation_id: string;
  kind: CheckKind;
  label: string;
  status: CheckStatus;
  message: string;
  rule: string;
  source: string;
  open: OpenTarget;
  qty_on_hand?: number | null;
}

export interface AnswerRecord {
  id: string;
  feature: string;
  machine_id: string | null;
  line_id: string | null;
  question: string;
  answer_text: string;
  results: CheckResult[];
  citation_count: number;
  verified_count: number;
  all_verified: boolean;
  summary: string;
  checks_version: string;
  changes_machine: boolean;
  verify_before_acting: string | null;
  verdict?: Verdict | null;
  my_verdict?: Verdict | null;
  created_at: string;
}

export interface AnswerCheck extends AnswerRecord {
  offered: boolean;
  wrong_before: { answer_id: string; what_wrong: string | null; at: string } | null;
  label: string;
}

export interface CheckIn {
  feature: AnswerFeature;
  machine_id: string | null;
  question: string;
  answer_text: string;
  citations: RawCitation[];
}

export interface FeedbackOut {
  answer: AnswerRecord;
  verdict: Verdict;
  what_wrong: string | null;
  correction_id: string | null;
  correction_note: string | null;
}
