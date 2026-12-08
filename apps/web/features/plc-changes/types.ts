/** Shapes of the PLC change tracking API (services/api/src/api/routes/plc_versions.py, brief 97).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them (PR integration
 *  notes); then these become aliases of the generated schema types. */

export type VersionSource = "upload" | "collector" | "sync";
export type RungChangeKind = "added" | "removed" | "changed" | "comment" | "moved";
export type TagCategory = "preset" | "setpoint" | "io" | "alarm" | "type" | "tag" | "comment" | "runtime";
export type FaultRateStatus = "rose" | "fell" | "no_change" | "too_soon";

export interface PlcVersion {
  id: string;
  machine_id: string;
  document_id: string | null;
  sha256: string;
  filename: string | null;
  controller_name: string | null;
  source: VersionSource;
  note: string | null;
  counts: Record<string, number>;
  imported_by: string | null;
  imported_at: string;
}

export interface VersionPage {
  items: PlcVersion[];
  next_cursor: string | null;
}

export interface ImportResult {
  version: PlcVersion;
  created: boolean;
  previous_version_id: string | null;
  change: { id: string; counts: Record<string, number> } | null;
  message: string;
}

export interface RungChange {
  program: string;
  routine: string;
  kind: "rung" | "line";
  change: RungChangeKind;
  citation: string;
  before_number: number | null;
  after_number: number | null;
  before_text: string | null;
  after_text: string | null;
  before_comment: string | null;
  after_comment: string | null;
  noise: boolean;
  alarm_related: boolean;
}

export interface TagChange {
  scope: string;
  name: string;
  change: "added" | "removed" | "changed";
  field: string;
  category: TagCategory;
  before: string | null;
  after: string | null;
  data_type: string | null;
  noise: boolean;
}

export interface ModuleChange {
  name: string;
  change: "added" | "removed" | "changed";
  fields: Record<string, [unknown, unknown]>;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
}

export interface AlarmChange {
  operand: string;
  change: "added" | "removed";
  citations: string[];
}

export interface StructureChange {
  kind: "program" | "routine" | "aoi" | "task";
  name: string;
  change: "added" | "removed";
}

export interface ChangeLink {
  id: string;
  change_id: string;
  incident_id: string | null;
  problem_report_id: string | null;
  note: string | null;
  created_at: string;
}

export interface PlcDiff {
  change_id: string;
  machine_id: string;
  from_version: PlcVersion;
  to_version: PlcVersion;
  counts: Record<string, number>;
  noise: Record<string, number>;
  truncated: boolean;
  include_noise: boolean;
  rungs: RungChange[];
  tags: TagChange[];
  modules: ModuleChange[];
  alarms: AlarmChange[];
  structure: StructureChange[];
  warnings: string[];
  links: ChangeLink[];
  read_only_note: string;
}

export interface FaultRate {
  status: FaultRateStatus;
  window_hours: number;
  before_count: number;
  after_count: number;
  before_minutes: number;
  after_minutes: number;
  new_codes: string[];
  message: string;
  rule: string;
}

export interface TimelineVersion extends PlcVersion {
  machine_name: string;
  previous_version_id: string | null;
  change_id: string | null;
  change_counts: Record<string, number>;
  fault_rate: FaultRate | null;
}

export interface FaultEvent {
  id: string;
  machine_id: string | null;
  started_at: string;
  ended_at: string;
  minutes: number;
  reason_code: string | null;
  reason_text: string | null;
}

export interface IncidentRef {
  id: string;
  machine_id: string | null;
  title: string;
  status: string;
  fault_code: string | null;
  started_at: string;
}

export interface Timeline {
  scope: "machine" | "line";
  line_id: string | null;
  machine_id: string | null;
  machines: { id: string; name: string }[];
  start: string;
  end: string;
  versions: TimelineVersion[];
  events: FaultEvent[];
  incidents: IncidentRef[];
  flagged: string[];
  rule: { key: string; text: string; source: string };
  read_only_note: string;
}

export interface AttachResult {
  link: ChangeLink;
  created: boolean;
  incident_event_added: boolean;
  url: string;
}

export interface DiffSummary {
  change_id: string;
  label: string;
  ai_status: "ok" | "not_configured" | "invalid_output" | "nothing_to_summarise";
  summary: string;
  highlights: string[];
  citations: string[];
  read_only_note: string;
  dropped: number;
}
