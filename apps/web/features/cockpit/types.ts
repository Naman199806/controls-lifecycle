/** Line owner cockpit (brief 123). Mirrors `api.routes.cockpit` (CockpitOut). Read-only: nothing here writes to a
 *  PLC, MES or CMMS, and every ranking and colour comes from fixed server rules (rules.today), never an AI. */
export type HealthState = "green" | "amber" | "red" | "unknown";
export type Trend = "up" | "down" | "flat" | "unknown";
export type TodayKind =
  | "incident" | "review_waiting" | "obsolete_no_spare" | "pm_due" | "milestone_due" | "meeting_action";

export interface CockpitOee { oee: number | null; availability: number | null; performance: number | null; quality: number | null }

export interface CockpitHealth {
  state: HealthState; label: string; rule: string; target: number; target_source: string;
  today: CockpitOee; week: CockpitOee; previous_week: CockpitOee;
  trend: Trend; oee_points_change: number | null; has_data: boolean; empty: string | null; source: string;
}

export interface CockpitLoss {
  key: string; label: string; minutes: number; dollars: number;
  machine_id: string | null; machine_name: string | null; machine_href: string | null; history_href: string | null;
}
export interface CockpitLosses { downtime?: import("@/components/metric/downtime-source").Downtime | null; /** The window the losses are over, e.g. "Last 7 days, 30 Nov to 7 Dec". */ window?: string; rows: CockpitLoss[]; cost_per_hour: number; cost_source: string; empty: string | null }

export interface CockpitTodayItem {
  rank: number; kind: TodayKind; ref: string; title: string; href: string; why: string; rule: string; score: number;
  machine: string | null; due_on: string | null; evidence: string[];
}
export interface CockpitToday {
  items: CockpitTodayItem[]; total: number; hidden: number; method_version: string; notes: string[]; empty: string | null;
}

export interface CockpitProject { id: string; title: string; status: string; due_on: string | null; owner: string | null; href: string }
export interface CockpitProjects { rows: CockpitProject[]; empty: string | null }

export interface CockpitChange {
  kind: "main" | "plc" | "parameter"; id: string; when: string; title: string; detail: string | null;
  machine: string | null; href: string;
}
export interface CockpitChanged {
  since: string; main: CockpitChange[]; plc: CockpitChange[]; parameters: CockpitChange[];
  empty_main: string | null; empty_plc: string | null; empty_parameters: string | null;
}

export interface Cockpit {
  line_id: string; line: string; plant: string; as_of: string;
  health: CockpitHealth; losses: CockpitLosses; do_today: CockpitToday;
  projects: CockpitProjects | null; changed: CockpitChanged;
  /** What of the last 7 days was not read (brief 358). */
  not_read?: import("@/features/kpis/gap-notice").NotRead | null;
}

export interface CockpitDigest { subject: string; text: string; link: string; as_of: string }
