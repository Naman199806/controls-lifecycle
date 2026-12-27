/** Plant go-live checklist (brief 207). Mirrors GoLiveFactsOut in services/api/src/api/routes/go_live.py.
 *  The API sends counted facts only; every status below is decided by the fixed rules in ./checklist.ts. */
export interface GoLiveFacts {
  downtime_source?: string | null;
  plant_id: string;
  plant_name: string;
  /** The line the checklist sends people to (the first line set up, else the first line). */
  line_id: string | null;
  shift_count: number;
  lines_total: number;
  lines_set_up: number;
  class_a_total: number;
  /** Class A machines whose record has at least 6 of the 9 things (same 9 as the machine record page). */
  class_a_ready: number;
  teams_total: number;
  class_a_with_owner: number;
  connections_mapped: number;
  signals_mapped: number;
  signals_live: number;
  /** Shifts that have at least one stored reading. */
  shifts_with_data: number;
  /** Minutes of the first downtime number computed from the plant's own readings; null before one exists. */
  first_downtime_minutes: number | null;
  tickets_routed: number;
  tickets_accepted: number;
  book_owner_set: boolean;
  book_bottleneck_set: boolean;
  book_has_fault_codes_or_docs: boolean;
  people_invited: number;
  roles_in_use: number;
  /** True when the readings come from the plant simulator or sample data: every number is labelled so. */
  data_simulated: boolean;
}

export type ItemKey =
  | "plant_shifts" | "first_line" | "machine_records" | "team_owners" | "data_connected" | "shift_of_data"
  | "first_downtime" | "first_ticket" | "line_book" | "people_invited";

export type ItemStatus = "done" | "partial" | "todo";

export interface ChecklistItem {
  key: ItemKey;
  title: string;
  status: ItemStatus;
  /** What is done so far, in plain words. */
  detail: string;
  /** What is missing; null when done. */
  missing: string | null;
  /** One button: where to go to fix it. */
  action: { label: string; href: string };
  /** True when the evidence behind this item is simulated or sample data. */
  simulated: boolean;
}

export type Trust = { level: "first" | "building" | "trusted"; label: string; shifts: number };

export interface Checklist {
  items: ChecklistItem[];
  done: number;
  total: number;
  allDone: boolean;
  /** All green on real data. All green on simulated data is a rehearsal, not a live plant. */
  live: boolean;
  trust: Trust;
  next: ChecklistItem | null;
}

/** The simulated readiness report (plantsim rehearse). Always labelled simulated. */
export interface RehearsalCheck { name: string; ok: boolean; detail: string }
export interface RehearsalReport {
  label: string;
  simulated: true;
  generated_at: string;
  plant_id: string;
  stations: { name: string; tags: number; ok: boolean; detail: string }[];
  checks: RehearsalCheck[];
  passed: number;
  total: number;
  /** Ground truth of the simulated shift: what the plant's tags should produce. */
  shift: { hours: number; stops: number; downtime_minutes: number; good_count: number };
}

export interface PilotHealthRow {
  downtime_source?: string | null;
  plan_id: string;
  tenant: string;
  plant: string;
  line: string;
  days_since_data: number | null;
  open_tickets: number;
  people_active_week: number;
  oee_pct: number | null;
  downtime_minutes_week: number | null;
  shifts_with_data: number;
  quiet: boolean;
  quiet_reason: string | null;
  /** True when the readings are simulated or sample data. */
  simulated: boolean;
}
export interface PilotHealth { generated_at: string; pilots: PilotHealthRow[] }
