/** Shapes of the goal routes (brief 225, services/api routes/goals.py). */
export type OwnerKind = "company" | "plant" | "department" | "team" | "person";
export type Health = "on_track" | "at_risk" | "off_track";

export interface Goal {
  id: string; title: string; owner_kind: OwnerKind; owner_id: string; owner_name: string;
  person_id: string; person_name: string; kpi_key: string | null; project_id: string | null;
  unit: string; baseline: number; target: number; direction: "up" | "down"; due: string;
  parent_goal_id: string | null; period_id: string; status: Health | "proposed";
  agreement: "proposed" | "accepted" | "sent_back"; awaiting_id: string | null; cadence: "weekly" | "monthly";
  projected: number | null; has_data: boolean;
  closed: boolean; can_edit: boolean; is_mine: boolean; needs_my_answer: boolean; can_check_in: boolean;
}

export interface Period { id: string; name: string; starts_on: string; ends_on: string; closed_at: string | null }
export interface Person { user_id: string; name: string }
export interface Meta {
  me: string; my_name: string; tenant_id: string; is_admin: boolean;
  settings: { period_kind: "quarterly" | "yearly"; peers_see_goals: boolean };
  periods: Period[]; people: Person[]; plants: { id: string; name: string }[]; departments: { id: string; name: string }[];
}
export interface GoalList { period: Period | null; goals: Goal[] }
export interface CheckIn { id: string; period_start: string; health: Health; note: string; value: number | null; author_name: string }
export interface HistoryEvent { id: string; action: string; actor_name: string; note: string; at: string }
export interface Prefill { value: number | null; previous: number | null; delta: number | null; health: Health; text: string }
export interface Cascade { rule: "sum" | "support"; ok: boolean; total: number | null; gap: number; message: string }
export interface Detail { goal: Goal; history: HistoryEvent[]; checkins: CheckIn[]; prefill: Prefill; cascade: Cascade | null }

export interface NewGoal {
  owner_kind: OwnerKind; owner_id: string; title: string; kpi_key: string | null; unit: string;
  baseline: number; target: number; due?: string; parent_goal_id?: string; person_name?: string; owner_name?: string;
}

export interface Scorecard {
  goals: Goal[]; to_answer: Goal[];
  kpis: { kpi_key: string; value: number | null; status: string; feed_hint?: string | null }[];
  projects: { id: string; line_id: string; title: string; status: string; due_date: string | null }[];
  overdue_tickets: { id: string; number: number; title: string; due_on: string; priority: string }[];
  changes: { on: string; goal_id: string | null; text: string }[];
}
