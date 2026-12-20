/** Shapes of the live numbers payload (rules.live_kpi.live_numbers). Hand-mirrored until the API route is registered and
 *  contracts/openapi.json carries it (see the PR's integration notes). Read-only: nothing here writes to a plant system. */
export interface OeeBlock {
  availability: number | null; performance: number | null; quality: number | null; oee: number | null;
  formula: Record<string, string>; warnings: string[]; source: string;
  inputs: { period_minutes: number; unplanned_downtime_minutes: number; planned_downtime_minutes: number; run_minutes: number; total_count: number; good_count: number; scrap_count: number };
}
export interface LiveKpiMachine { id: string; name: string; state: string; since: string | null; oee: OeeBlock }
export interface LastFixOut { what: string; cause: string; minutes: number | null; fixed_by: string; fixed_at: string; href: string; why: string }
export interface ActNow {
  kind: "machine_stopped" | "line_behind"; title: string; why: string; machine_id: string | null;
  stopped_minutes: number | null; usual_minutes: number | null; behind_pct: number | null;
  last_fix: LastFixOut | null; on_shift: string[];
  ticket: { line_id: string; machine_id: string | null; fault_code: string | null; title: string };
}
export interface Thresholds { default_stop_minutes: number; behind_plan_pct: number; min_history: number }
export interface Reconciliation {
  checked: boolean; ok: boolean; difference: number; difference_pct: number | null;
  health_item: { kind: string; severity: string; title: string; detail: string } | null;
}
export interface LiveKpis {
  line: { id: string; name: string }; as_of: string; shift_start: string; shift_end: string; closed: boolean;
  refresh_seconds: number; oee: OeeBlock; machines: LiveKpiMachine[]; act_now: ActNow | null;
  plan: { total: number; expected_now: number; actual: number };
  thresholds: Thresholds; reconciliation: Reconciliation; source: string;
}
