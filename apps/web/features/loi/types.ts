/** Design-partner LOI types (brief 135). Mirrors services/api/src/api/routes/loi.py (Loi* models in openapi.json). */
export type LoiStatus = "draft" | "sent" | "signed" | "declined" | "expired";
export type LoiCriterionKey = "time_to_fix" | "repeat_stops" | "discontinued_parts" | "oee_change";

export interface LoiCriterion { key: LoiCriterionKey; target: number }

export interface Loi {
  id: string;
  plant_name: string;
  contact_name: string;
  contact_title: string | null;
  contact_email: string;
  line_name: string;
  pilot_start: string;
  pilot_days: number;
  success_criteria: LoiCriterion[];
  price_after_pilot: number;
  currency: string;
  status: LoiStatus;
  sent_at: string | null;
  signed_on: string | null;
  decided_at: string | null;
  signed_file_ref: string | null;
  notes: string | null;
  link: string | null;
  link_expires_at: string | null;
  days_since_sent: number | null;
  needs_reminder: boolean;
  created_at: string;
  updated_at: string;
}

export interface LoiPage { items: Loi[]; next_cursor: string | null }

export interface LoiSummary {
  counts: Record<LoiStatus, number>;
  signed: number;
  deck_line: string;
  reminders: Loi[];
  remind_after_days: number;
}

export interface LoiCriterionOption { key: LoiCriterionKey; label: string; sentence: string; unit: string; max_target: number }

export interface LoiOptions {
  criteria: LoiCriterionOption[];
  published_price: number;
  currency: string;
  pilot_days: number;
  remind_after_days: number;
  link_days: number;
  footer: string;
}

export interface LoiIn {
  plant_name: string;
  contact_name: string;
  contact_title: string | null;
  contact_email: string;
  line_name: string;
  pilot_start: string;
  success_criteria: LoiCriterion[];
  price_after_pilot: number;
  notes: string | null;
}

export interface LoiEmail { to: string; subject: string; body: string; link: string; attachment: string }
export interface LoiSent { loi: Loi; email: LoiEmail; sent_by_racklore: boolean }

/** The form's text state: every field is a string until it is checked. */
export interface LoiDraft {
  plant_name: string;
  contact_name: string;
  contact_title: string;
  contact_email: string;
  line_name: string;
  pilot_start: string;
  price: string;
  notes: string;
  criteria: Partial<Record<LoiCriterionKey, string>>;
}
