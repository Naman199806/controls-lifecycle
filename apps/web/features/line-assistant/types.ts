/** Shapes of the line assistant API (services/api/src/api/routes/line_assistant.py).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

export type CitationKind =
  | "kpi" | "loss" | "event" | "events" | "flag" | "param" | "work_order" | "part" | "risk" | "proposal"
  | "alarm" | "machine" | "fault_code" | "manual" | "plc";
export type AiStatus = "used" | "not_needed" | "not_configured" | "failed" | "unparsed";
export type RefusalKind = "safety" | "read_only" | "compatibility" | "out_of_scope";

export interface NumberRef { text: string; source: string }
export interface Evidence { text: string; sources: string[]; numbers: NumberRef[] }
export interface LineCitation { id: string; kind: CitationKind; label: string; href?: string | null }
export interface MissingData { section: string; label: string; import_hint: string }
export interface AskAction {
  kind: "proposal" | "troubleshoot";
  label: string;
  href: string;
  machine_id?: string | null;
  fault_code?: string | null;
}
export interface Dropped { section: "summary" | "evidence"; reason: string; text: string }

export interface LineAnswer {
  line_id: string;
  question: string;
  refused: boolean;
  refusal_kind: RefusalKind | null;
  refusal: string | null;
  summary: string | null;
  evidence: Evidence[];
  citations: LineCitation[];
  missing: MissingData[];
  not_covered: string | null;
  actions: AskAction[];
  ai_status: AiStatus;
  dropped: Dropped[];
  tool_calls: string[];
  label: string;
}

export interface Suggestion { question: string; why: string }
export interface Suggestions { line_id: string; items: Suggestion[]; missing: MissingData[] }

export type Rating = "right" | "partly" | "wrong";
export interface FeedbackIn { rating: Rating; note: string }
/** One remembered question and its answer (browser storage for now, see PR integration notes). */
export interface HistoryEntry { id: string; question: string; at: string; answer: LineAnswer }
