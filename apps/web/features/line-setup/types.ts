/** Add a line, step by step (brief 196). Shapes match services/api routes/line_setup.py. */
export type StepKey = "basics" | "stations" | "machines" | "people" | "check";
export type Klass = "A" | "B" | "C";

export interface PlannedStop { name: string; minutes_per_shift: number }
export interface Basics {
  products?: string[];
  shift_pattern?: string | null;
  ideal_rate_per_min?: number | null;
  planned_stops?: PlannedStop[];
}
export interface Person { name: string; user_id?: string | null }
export interface People { owner?: Person | null; maintenance_lead?: Person | null }

export interface SetupMachine {
  id: string; name: string; station_id: string | null; position: number;
  vendor: string | null; model: string | null; category: string;
  catalog_number: string | null; serial: string | null; install_year: number | null; criticality_class: Klass | null;
}
export interface SetupStation {
  id: string; name: string; position: number; is_bottleneck: boolean; buffer_after: number | null; machines: SetupMachine[];
}
export interface CheckItem { key: string; label: string; done: boolean; step: StepKey; detail: string; required: boolean }
export interface Setup {
  line_id: string; line_name: string; plant_id: string; basics: Basics; people: People; step: number; sample: boolean;
  finished_at: string | null; stations: SetupStation[]; unassigned: SetupMachine[]; checklist: CheckItem[]; ready: boolean;
}

export interface StationDraft { id?: string; name: string; is_bottleneck?: boolean; buffer_after?: number | null }
export interface MachineDraft {
  name: string; station_id: string; vendor?: string | null; model?: string | null; category?: string | null;
  catalog_number?: string | null; serial?: string | null; install_year?: number | null; criticality_class?: Klass | null;
}
export interface ImportRow {
  station: string; machine: string; vendor?: string | null; model?: string | null; catalog_number?: string | null;
  serial?: string | null; install_year?: number | null; criticality_class?: Klass | null; bottleneck?: boolean;
}
