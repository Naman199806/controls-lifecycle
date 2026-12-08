/** Shapes of the voice API (services/api/src/api/routes/voice.py, POST /lines/{id}/voice).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

export type VoiceLang = "en" | "es" | "pt" | "hi" | "vi" | "zh";
export type VoiceIntent =
  | "ask_fault" | "current_fault" | "ask_stock" | "log_event" | "handover" | "open_incident" | "unknown";
export type VoiceStatus = "answer" | "confirm" | "clarify" | "refused";
export type RefusalKind = "safety" | "read_only" | "outside_line";

export interface MachineRef { id: string; name: string; href: string }
export interface Slots {
  fault_code: string | null;
  catalog_number: string | null;
  event_kind: "action" | "check" | "part_used" | "measurement" | "note" | null;
  result: "worked" | "did_not_work" | null;
  value: number | null;
  unit: string | null;
  handover_to: string | null;
}
export interface AnswerLine { text: string; source: string | null; href: string | null }
export interface ApiCall { method: "POST"; path: string; body: Record<string, unknown>; label: string }
export interface ConfirmCard {
  title: string;
  lines: string[];
  readback: string;
  speak: string;
  hint: string;
  incident_id: string | null;
  calls: ApiCall[];
}
export interface SafetyNote { key: string; text: string; source: string }
export interface VoiceLink { label: string; href: string }

export interface VoiceReply {
  line_id: string;
  line_name: string;
  language: VoiceLang;
  speech_locale: string;
  transcript: string;
  intent: VoiceIntent;
  status: VoiceStatus;
  machine: MachineRef | null;
  slots: Slots;
  say: string;
  speak: string;
  answer: AnswerLine[];
  confirm: ConfirmCard | null;
  candidates: MachineRef[];
  refusal_kind: RefusalKind | null;
  safety: SafetyNote[];
  links: VoiceLink[];
  source: "rules" | "ai";
  ai_status: "not_needed" | "used" | "not_configured" | "failed" | "unparsed";
  label: string;
}

export interface VoiceRequest { text: string; language: VoiceLang; machine_id?: string | null; use_ai?: boolean }
