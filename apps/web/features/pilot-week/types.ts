/** Weekly pilot check-in types (brief 147). Mirrors services/api/src/api/routes/pilot_week.py and
 *  packages/rules/src/rules/pilot_week.py (PilotWeek* models). */
export type Rag = "green" | "amber" | "red";
export type CriterionState = "met" | "moving" | "off_track" | "not_started";
export type Trend = "up" | "down" | "flat" | "new" | "none";
export type FlagRule = "criterion_off_track" | "data_gap" | "rejected_answers" | "usage_dropped";

import type { Downtime } from "@/components/metric/downtime-source";

export interface PilotWeekListItem {
  plan_id: string;
  tenant: string;
  plant: string;
  line: string;
  start: string;
  end: string;
  week: number;
  weeks_total: number;
  pilot_day: number;
  status: Rag;
  status_reason: string;
  to_raise: number;
}

export interface PilotWeekWindow { week: number; start: string; end: string }

export interface PilotWeekCriterion {
  key: string;
  label: string;
  unit: string;
  direction: string;
  target: number;
  value: number | null;
  previous: number | null;
  trend: Trend;
  state: CriterionState;
  confirmed_met: boolean | null;
  last_evidence_at: string | null;
  ref: string;
  reason: string;
}

export interface PilotWeekImpact {
  status: string;
  headline: string;
  recovered_minutes_per_month: number | null;
  mttr_before_minutes: number | null;
  mttr_after_minutes: number | null;
  repeat_stops_before: number | null;
  repeat_stops_after: number | null;
  notes: string[];
  method_version: string | null;
}

export interface PilotWeekStops {
  logged: number;
  handled_with_racklore: number;
  open_at_end: number;
  last_stop_at: string | null;
  handled_refs: string[];
  not_handled_refs: string[];
}

export interface PilotWeekAnswers {
  shown: number;
  confirmed: number;
  partly: number;
  rejected: number;
  unanswered: number;
  previous_week_shown: number | null;
}

export interface PilotWeekGap { key: string; message: string; ref: string; days: number | null }

export interface PilotWeekFlag { rule: FlagRule; severity: "red" | "amber"; message: string; ref: string }

export interface PilotWeek {
  downtime?: Downtime | null;
  plan_id: string;
  line_id: string;
  tenant: string;
  plant: string;
  line: string;
  week: number;
  weeks_total: number;
  window: PilotWeekWindow;
  as_of: string;
  is_current: boolean;
  pilot_day: number;
  pilot_days: number;
  criteria: PilotWeekCriterion[];
  impact: PilotWeekImpact | null;
  stops: PilotWeekStops;
  answers: PilotWeekAnswers;
  gaps: PilotWeekGap[];
  flags: PilotWeekFlag[];
  to_raise: PilotWeekFlag[];
  status: Rag;
  status_reason: string;
  method_version: string;
}
