import type { PartsNotRead } from "../parts-read/logic";
import type { Reading } from "@/features/reading/notes";

/**
 * Line KPI API shapes. They mirror the pydantic models in services/api/src/api/routes/kpis.py.
 * Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once main.py registers the
 * router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type MesKind = "downtime" | "production";

export interface KpiRejectedRow { row: number; reason: string }
export interface KpiUnmatchedRow { row: number; machine_ref: string | null; line_ref: string | null; reason: string; waiting?: boolean }

export interface KpiWindow { start: string; end: string; days: number }

export interface KpiInputs {
  period_minutes: number;
  planned_downtime_minutes: number;
  planned_production_minutes: number;
  unplanned_downtime_minutes: number;
  run_minutes: number;
  total_count: number;
  good_count: number;
  scrap_count: number;
  ideal_output_minutes: number;
  periods: number;
}

export interface KpiOee {
  key: string;
  label: string;
  availability: number | null;
  performance: number | null;
  quality: number | null;
  oee: number | null;
  inputs: KpiInputs;
  formula: Record<string, string>;
  warnings: string[];
  source: string;
  parts_not_read?: PartsNotRead | null;       // brief 383: not in inputs.good_count, nor in OEE
}

export interface KpiChange {
  oee_points: number | null;
  availability_points: number | null;
  performance_points: number | null;
  quality_points: number | null;
  direction: "up" | "down" | "flat" | "unknown";
}

export interface KpiLoss {
  key: string;
  label: string;
  machine_id: string | null;
  machine_name: string | null;
  machine_href: string | null;
  risk_score?: number | null;
  reason_code: string | null;
  reason_text: string | null;
  minutes: number;
  events: number;
  share: number;
  cumulative_share: number;
}

export interface KpiReliability {
  machine_id: string;
  machine_name: string | null;
  failures: number;
  downtime_minutes: number;
  planned_minutes: number;
  basis_minutes: number;
  mtbf_minutes: number | null;
  mttr_minutes: number | null;
  formula: Record<string, string>;
}

export interface LineKpis {
  /** Brief 357: the window's downtime and the record the losses and MTTR are counted from. */
  downtime?: import("@/components/metric/downtime-source").Downtime | null;
  line: { id: string; name: string };
  window: KpiWindow;
  previous_window: KpiWindow;
  current: KpiOee;
  previous: KpiOee;
  change: KpiChange;
  trend: KpiOee[];
  by_shift: KpiOee[];
  by_machine: KpiOee[];
  pareto_reason: KpiLoss[];
  pareto_machine: KpiLoss[];
  top_losses: KpiLoss[];
  reliability: KpiReliability[];
  planned_downtime_minutes: number;
  data: { runs: number; events: number };
  source: string;
  /** The machines the unread source feeds (brief 358). */
  gap_machines?: string[];
  /** Stretches nothing could be read for (briefs 336, 358); left out of every number. */
  gaps?: { start: string; end: string; reason: string }[];
}

export interface KpiTopLoss extends KpiLoss { line_id: string | null; line_name: string | null }

export interface KpiSummary {
  has_data: boolean;
  window: KpiWindow;
  current: KpiOee;
  previous: KpiOee;
  change: KpiChange;
  top_loss: KpiTopLoss | null;
  lines: { id: string; name: string; href: string; oee: number | null; availability: number | null; performance: number | null; quality: number | null }[];
  source: string;
}

export interface KpiImport {
  readings?: Reading[];
  id: string;
  filename: string;
  kind: MesKind;
  file_type: "csv" | "xlsx";
  total_rows: number;
  imported_rows: number;
  rejected_rows: number;
  matched_rows: number;
  unmatched_rows: number;
  /** Rows whose machine name is still a question (brief 358). */
  waiting_rows?: number;
  rejected: KpiRejectedRow[];
  unmatched: KpiUnmatchedRow[];
  warnings?: { row: number; message: string }[];
  created_at?: string | null;
}
