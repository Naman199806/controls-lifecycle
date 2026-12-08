/** SOP, one-point lesson and skills-matrix shapes, as services/api/src/api/routes/sops.py returns them (brief 95).
 *  The router is not in contracts/openapi.json until it is registered in api.main (see the PR's integration notes);
 *  these mirror its pydantic models field for field. */

export type SopKind = "sop" | "opl";
export type SopStatus = "draft" | "in_review" | "approved";
export type StepKind = "prepare" | "isolate" | "hands_on" | "inspect" | "restore" | "verify";
export type HazardKind =
  | "electrical" | "mechanical" | "pinch" | "crush" | "cut" | "pneumatic" | "hydraulic" | "stored_energy"
  | "thermal" | "chemical" | "fall" | "noise" | "other";

export interface PhotoRef { incident_id: string; event_id: string; caption: string }
export interface Hazard { kind: HazardKind; text: string; cites: string[] }
export interface PartLine { catalog: string; description: string; qty: number; cites: string[] }
export interface Step { id: string; kind: StepKind; text: string; caution: string; photo: PhotoRef | null; cites: string[] }

export interface SopDoc {
  kind: SopKind;
  hazards: Hazard[];
  ppe: string[];
  tools: string[];
  parts: PartLine[];
  steps: Step[];
  cautions: string[];
  key_point: string;
  photo: PhotoRef | null;
}

export interface Issue { code: string; message: string; field: string | null; blocking: boolean }
export interface CheckResult { ready: boolean; issues: Issue[]; policy_version: string; source: string }

export interface DraftItem { origin: "ai" | "record"; cites: string[] }
export interface DraftMeta {
  ai_status: "ok" | "not_configured" | "failed" | "no_evidence" | "skipped";
  message: string | null;
  model: string | null;
  label: string;
  items: Record<string, DraftItem>;
  dropped: { path: string; reason: string }[];
}

export interface HistoryEntry {
  version: number;
  from_status: SopStatus | null;
  to_status: SopStatus;
  reason: string | null;
  changed_by: string | null;
  changed_at: string;
}

export interface Sop {
  id: string;
  line_id: string;
  line_name: string | null;
  machine_id: string | null;
  machine_name: string | null;
  fault_code: string | null;
  kind: SopKind;
  status: SopStatus;
  title: string;
  doc: SopDoc;
  check: CheckResult;
  draft: DraftMeta;
  source_incident_id: string | null;
  source_report_id: string | null;
  version: number;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string;
  updated_at: string;
  href: string;
  phone_href: string;
  pdf_path: string;
  history: HistoryEntry[] | null;
}

export interface SopList { items: Sop[]; next_cursor: string | null }

export interface Signoff {
  id: string;
  sop_id: string;
  sop_version: number;
  sop_title: string;
  person_id: string;
  person_name: string;
  trainer_person_id: string | null;
  trainer_name: string | null;
  note: string | null;
  signed_at: string;
}

export interface SopMatch {
  id: string; kind: SopKind; title: string; fault_code: string | null; version: number;
  match: "fault_code" | "machine"; href: string; phone_href: string;
}

export interface Person { id: string; line_id: string; name: string; shift: string; role: string | null; active: boolean }

export interface SkillEvidence {
  kind: "incident_fixed" | "incident_assisted" | "sop_signoff" | "trained_other";
  ref: string;
  label: string;
  at: string | null;
}

export interface Skill {
  id: string | null;
  key: string;
  name: string;
  kind: "machine" | "fault_code";
  machine_id: string | null;
  fault_code: string | null;
  sop_count: number;
  sop_href: string | null;
}

export interface Cell {
  person_id: string;
  skill_key: string;
  level: number;
  label: string;
  proposed_level: number | null;
  proposed_label: string | null;
  reasons: string[];
  evidence: SkillEvidence[];
  confirmed_at: string | null;
}

export interface Gap {
  skill_key: string;
  skill_name: string;
  shift: string;
  severity: "nobody" | "single";
  best_level: number;
  people: string[];
  message: string;
  machine_id: string | null;
  sop_href: string | null;
}

export interface Matrix {
  line_id: string;
  line_name: string;
  skills: Skill[];
  people: Person[];
  shifts: string[];
  cells: Cell[];
  gaps: Gap[];
  min_level: number;
  levels: { level: number; label: string }[];
  note: string;
  policy_version: string;
  source: string;
}
