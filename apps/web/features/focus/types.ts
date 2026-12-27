import type { components } from "@/lib/api/schema";
/** GET/PUT/DELETE /focus and GET /focus/home (services/api/src/api/routes/focus.py, brief 141). Hand-mirrored until
 *  the lead registers the router and regenerates contracts/openapi.json (see PR integration notes). */

export type FocusSource = "admin" | "pilot" | "default";

export interface FocusSetting {
  enabled: boolean;
  /** admin: an owner/admin chose; pilot: on because the company has a pilot; default: off, no pilot. */
  source: FocusSource;
  pilot_line_id: string | null;
  pilot_line_name: string | null;
  updated_by: string | null;
  updated_at: string | null;
  can_edit: boolean;
  why: string;
}

export type FocusNumberKey = "downtime_minutes" | "mttr_minutes" | "repeat_stops";

export interface FocusNumber {
  key: FocusNumberKey;
  label: string;
  unit: string;
  this_week: number | null;
  baseline_week: number | null;
  /** this_week - baseline_week; lower is better for all three. */
  change: number | null;
  better: boolean | null;
}

export interface FocusWindow { since: string; until: string; days: number; label: string; stops: number }

export interface FocusOpenStop {
  id: string;
  title: string;
  severity: number;
  status: string;
  started_at: string;
  machine_id: string | null;
  machine: string | null;
  fault_code: string | null;
}

export interface FocusFixFirst {
  machine_id: string | null;
  machine: string;
  fault: string;
  basis: string;
  stops: number;
  downtime_minutes: number;
  last_stop: string;
  evidence: string[];
}

export interface FocusHome {
  downtime?: import("@/components/metric/downtime-source").Downtime | null;
  baseline_source?: string | null;
  work_orders_only?: components["schemas"]["WorkOrdersAloneOut"] | null;
  line_id: string;
  line_name: string;
  as_of: string;
  week: FocusWindow;
  baseline: FocusWindow;
  numbers: FocusNumber[];
  open_stops: FocusOpenStop[];
  /** The window `fix_first` ranks over (the offline sample names it; the API ranks the last 30 days). */
  loss_window?: FocusWindow;
  fix_first: FocusFixFirst[];
  notes: string[];
  method: string;
  fix_first_rule: string;
}
