/** Pilot onboarding shapes (brief 107), as services/api/src/api/routes/pilot.py returns them. The router is not in
 *  contracts/openapi.json until it is registered in api.main (see the PR's integration notes); these mirror its
 *  pydantic models field for field. Replace with `components["schemas"]` once regenerated. */
import type { ImpactResult } from "@/features/impact/types";

export type CardKey = "plc" | "robot_hmi" | "manuals" | "spares" | "work_orders";
export type ResultKind = "parts_found" | "stop_avoided" | "downtime_reduced" | "repeat_fault_fixed" | "knowledge_added" | "other";
export type Unit = "parts" | "hours" | "faults" | "machines" | "usd" | "count";

export interface CardLayout { key: CardKey; label: string; reads: string; accepts: string; never_writes: string }
export interface PilotLayout {
  cards: CardLayout[]; default_cost_per_hour: number; default_cost_source: string; window_days: number;
  result_kinds: ResultKind[]; units: Unit[]; headline_templates: Record<string, string>;
}

export interface Baseline {
  downtime_hours?: number | null; mttr_hours?: number | null; repeat_faults?: number | null; failures?: number | null;
  since?: string; until?: string; captured_at?: string; source?: string;
}

export interface Pilot {
  id: string; line_id: string; start_date: string; goals: string[]; baseline: Baseline; cost_per_hour: number;
  cost_source: string; status: "active" | "closed"; created_at: string; updated_at: string;
}

export interface Card extends CardLayout { done: boolean; count: number; detail: string }

export interface Onboarding {
  line_id: string; line: string; plant_id: string; plant: string; machines: number; pilot: Pilot | null;
  cost_per_hour: number; cost_source: string; cost_is_default: boolean; cards: Card[]; done: number;
  missing: CardKey[]; ready_for_report: boolean;
}

export interface ReviewItem {
  kind: "machine" | "part"; ref: string; label: string; detail: string; count: number; impact_hours: number;
  impact_cost: number; machine_id: string | null; target: "work_orders" | "review";
}
export interface ReviewQueue { line_id: string; cost_per_hour: number; items: ReviewItem[] }

export interface ObsoletePart {
  device_id: string; machine_id: string; machine: string; device_name: string; catalog_number: string;
  lifecycle_status: "discontinued" | "end_of_life"; lifecycle_source: string | null; spares_on_shelf: number | null;
  evidence: string[];
}
export interface RepeatFault {
  machine_id: string | null; machine: string; fault: string; by: "failure_code" | "description"; occurrences: number;
  hours_lost: number; cost: number; without_downtime: number; first_opened: string; last_opened: string; evidence: string[];
}
export interface PmGap { machine_id: string; machine: string; failures: number; hours_lost: number; evidence: string[] }
export interface KnowledgeGap { machine_id: string; machine: string; missing: ("manual" | "fault_codes")[]; evidence: string[] }
export interface Kpis { since: string; until: string; failures: number; downtime_hours: number; mttr_hours: number | null; repeat_faults: number }

export interface LineHealth {
  line_id: string; line: string; plant: string; as_of: string; cost_per_hour: number; cost_source: string; machines: number;
  obsolete: {
    installed: number; no_spare: number | null; spares_checked: boolean; unknown: number; rows: ObsoletePart[];
    evidence: string[]; no_spare_evidence: string[]; unknown_evidence: string[];
  };
  faults: { window_days: number; since: string; until: string; failures: number; rows: RepeatFault[]; total_hours: number;
    total_cost: number; evidence: string[] };
  pm_gaps: PmGap[]; knowledge_gaps: KnowledgeGap[]; kpis: Kpis;
  headline: { template_id: string; text: string; values: Record<string, unknown> };
  missing: CardKey[]; method: string[]; method_version: string; labels: Record<string, string>;
  pdf_filename: string; xlsx_filename: string;
}

export interface PilotResult {
  id: string; pilot_id: string; kind: ResultKind; value: number; unit: Unit; summary: string; evidence_ids: string[];
  created_at: string; confirmed: boolean; confirmed_by: string | null; confirmed_at: string | null;
}
export interface KpiCompare { key: string; label: string; baseline: number | null; now: number | null; change: number | null }
export interface Tracker {
  pilot: Pilot; line: string; plant: string; as_of: string; now: Kpis; compare: KpiCompare[];
  /** rules.impact (brief 140): windows, every number with its formula, and the comparability checks. */
  impact: ImpactResult;
  /** Brief 357: where "now" was counted from, and a sentence when the baseline used the other record. */
  now_source?: string | null; source_note?: string | null;
  downtime_cost_change: number | null; results: PilotResult[]; confirmed: number; waiting: number; report_filename: string;
}

export interface PilotIn { start_date?: string; goals: string[]; cost_per_hour: number; cost_source: string }
export interface ResultIn { kind: ResultKind; value: number; unit: Unit; summary: string; evidence_ids: string[] }
