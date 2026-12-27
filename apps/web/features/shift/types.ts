/** Shapes of the shift handover and meeting routes (services/api/src/api/routes/shifts.py, brief 93).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

import type { NotRead } from "../kpis/gap-notice";

export type TileKey = "safety" | "quality" | "delivery" | "cost";
export type TileStatus = "green" | "red" | "no_data";
export type ReportStatus = "draft" | "signed" | "acknowledged";
export type Category = "safety" | "quality" | "delivery" | "cost" | "other";
export type ActionStatus = "open" | "done" | "cancelled";
export type ActionState = "open" | "overdue" | "done" | "cancelled";

export interface ShiftDef { name: string; start: string; end: string }

export interface Thresholds {
  max_safety_events: number;
  max_scrap_rate: number;
  max_spec_flags: number;
  min_attainment: number;
  max_unplanned_minutes: number;
}

export interface Calendar {
  line_id: string;
  tz: string;
  shifts: ShiftDef[];
  planned_output: number | null;
  thresholds: Thresholds;
  is_default: boolean;
  updated_at?: string | null;
}

export interface ShiftWindow { name: string; day: string; start: string; end: string; key: string }

export interface Tile {
  key: TileKey;
  label: string;
  status: TileStatus;
  value: number | null;
  unit: string;
  display: string;
  reasons: string[];
  rule: string;
  source: string;
}

export interface Fact { id: string; label: string; text: string; href: string | null }
export interface Section { key: string; title: string; facts: Fact[] }

export interface NarrativeLine { text: string; cites: string[]; cite_labels: string[] }
export interface Narrative {
  origin: "ai" | "person" | "none";
  label: string;
  status: string | null;
  message?: string | null;
  lines: NarrativeLine[];
  dropped: string[];
  model?: string | null;
}

export interface Edit { at: string; by?: string | null; by_name?: string | null; field: string }
export interface Ref { id: string; name: string }

export interface ShiftReport {
  downtime?: import("@/components/metric/downtime-source").Downtime | null;
  id: string;
  href: string;
  line: Ref;
  shift_name: string;
  shift_day: string;
  start_at: string;
  end_at: string;
  status: ReportStatus;
  tiles: Tile[];
  numbers: Record<string, unknown>;
  sections: Section[];
  narrative: Narrative;
  lead_notes: string | null;
  safety: { events: number | null; notes: string | null };
  edits: Edit[];
  built_at: string;
  not_read?: NotRead | null;
  signed_name: string | null;
  signed_at: string | null;
  acknowledged_name: string | null;
  acknowledged_at: string | null;
  can_edit: boolean;
  can_sign: boolean;
  can_acknowledge: boolean;
  summary_text: string;
}

export interface ReportListItem {
  id: string;
  href: string;
  shift_name: string;
  shift_day: string;
  start_at: string;
  end_at: string;
  status: ReportStatus;
  red_tiles: string[];
}

export interface ShiftOverview {
  line: Ref;
  calendar: Calendar;
  now: string;
  current: ShiftWindow | null;
  last_ended: ShiftWindow | null;
  last_report: ReportListItem | null;
  needs_build: boolean;
  reports: ReportListItem[];
}

export interface ReportEdit {
  narrative_text?: string;
  lead_notes?: string | null;
  safety_events?: number | null;
  safety_notes?: string | null;
  by_name?: string | null;
}

export interface MeetingAction {
  id: string;
  title: string;
  category: Category;
  owner_name: string | null;
  due_on: string | null;
  status: ActionStatus;
  state: ActionState;
  carried: boolean;
  problem_key: string | null;
  meeting_day: string;
  incident_action_id: string | null;
  incident_id: string | null;
  incident_title: string | null;
  incident_href: string | null;
  created_at: string;
  done_at: string | null;
}

export interface NewMeetingAction {
  title?: string;
  category?: Category;
  owner_name?: string | null;
  due_on?: string | null;
  problem_key?: string | null;
  incident_action_id?: string | null;
}

export interface Problem {
  key: string;
  label: string;
  machine_id: string | null;
  machine_name: string | null;
  machine_href: string | null;
  reason_code: string | null;
  reason_text: string | null;
  minutes: number;
  events: number;
  action: MeetingAction | null;
}

export interface TrendDay { day: string; statuses: Record<TileKey, TileStatus> }

export interface IncidentActionRef {
  id: string;
  title: string;
  due_on: string | null;
  incident_id: string;
  incident_title: string;
  incident_href: string;
}

export interface MeetingBoard {
  downtime?: import("@/components/metric/downtime-source").Downtime | null;
  line: Ref;
  today: string;
  window_start: string;
  window_end: string;
  tiles: Tile[];
  numbers: Record<string, unknown>;
  trend: TrendDay[];
  problems: Problem[];
  actions: MeetingAction[];
  overdue: number;
  carried: number;
  incident_actions: IncidentActionRef[];
  last_report: ReportListItem | null;
  calendar_is_default: boolean;
}
