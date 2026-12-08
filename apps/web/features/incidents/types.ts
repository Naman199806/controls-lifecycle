/** Shapes of /incidents* (services/api/src/api/routes/incidents.py).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

export type IncidentStatus = "open" | "monitoring" | "resolved" | "closed";
export type EventKind =
  | "note" | "observation" | "action" | "check" | "part_used" | "handover" | "status_change" | "measurement"
  | "photo" | "ai_suggestion";
export type EventResult = "worked" | "did_not_work" | "partial";
export type ActionKind = "containment" | "corrective" | "preventive";
export type ActionStatus = "open" | "done" | "cancelled";
export type SummaryStatus = "ok" | "not_configured" | "failed" | "no_events" | "skipped";
export type PrefillSource = "blank" | "machine" | "live" | "downtime" | "troubleshoot";

export interface IncidentLinks { machine: string | null; fault_code: string | null; downtime: string | null }

export interface Incident {
  id: string;
  title: string;
  status: IncidentStatus;
  severity: number;
  severity_label: string;
  fault_code: string | null;
  machine_id: string | null;
  machine_name: string | null;
  line_id: string | null;
  line_name: string | null;
  started_at: string;
  resolved_at: string | null;
  closed_at: string | null;
  downtime_event_id: string | null;
  opened_by: string | null;
  owner_id: string | null;
  summary: string | null;
  fix_text: string | null;
  created_at: string;
  updated_at: string;
  href: string;
  links: IncidentLinks;
}

export interface IncidentPage { items: Incident[]; next_cursor: string | null }

export interface IncidentEvent {
  id: string;
  ts: string;
  kind: EventKind;
  kind_label: string;
  text: string;
  result: EventResult | null;
  data: Record<string, unknown>;
  author_id: string | null;
  author_name: string | null;
  mine: boolean;
  backdated: boolean;
  backdate_reason: string | null;
  corrects: string | null;
  superseded_by: string | null;
  gap_seconds: number | null;
  created_at: string;
}

export interface ActionItem {
  id: string;
  incident_id: string;
  incident_title: string;
  incident_href: string;
  machine_id: string | null;
  kind: ActionKind;
  title: string;
  owner_id: string | null;
  due_on: string | null;
  status: ActionStatus;
  source_event_id: string | null;
  deferred_reason: string | null;
  work_order_id: string | null;
  work_order_external_id: string | null;
  created_at: string;
  done_at: string | null;
}

export interface SummaryLine { text: string; cites: string[] }
export interface SummarySection { key: string; title: string; lines: SummaryLine[] }
export interface SuggestedAction { kind: ActionKind; title: string; cites: string[] }
export interface SummaryBody {
  label?: string;
  sections?: SummarySection[];
  suggested_actions?: SuggestedAction[];
  dropped?: string[];
}

export interface SummaryVersion {
  id: string;
  origin: "ai" | "person";
  label: string;
  text: string;
  body: SummaryBody;
  model: string | null;
  created_by: string | null;
  created_at: string;
}

export interface PartUsed {
  catalog: string;
  series: string | null;
  qty: number;
  manufacturer: string | null;
  event_id: string;
  lifecycle_status: string | null;
  lifecycle_source: string | null;
  on_shelf: number;
}

export interface Person { user_id: string; name: string | null; is_you: boolean }

export interface IncidentView extends Incident {
  events: IncidentEvent[];
  actions: ActionItem[];
  current_summary: SummaryVersion | null;
  handover: IncidentEvent | null;
  parts: PartUsed[];
  people: Person[];
  tries: Record<EventResult, number>;
  downtime_seconds: number;
  close_blockers: string[];
  as_of: string;
  refresh_seconds: number;
}

export interface Similar { incident: Incident; score: number; reasons: string[] }

export interface Prefill {
  title: string;
  machine_id: string | null;
  machine_name: string | null;
  line_id: string | null;
  fault_code: string | null;
  started_at: string;
  severity: number;
  downtime_event_id: string | null;
  source: PrefillSource;
  live_state: string | null;
  seen_before: Similar[];
}

export interface NewIncident {
  title: string;
  machine_id?: string | null;
  severity: number;
  fault_code?: string | null;
  started_at?: string | null;
  downtime_event_id?: string | null;
}

export interface NewEvent {
  kind: Exclude<EventKind, "status_change">;
  text?: string;
  result?: EventResult | null;
  data?: Record<string, unknown>;
  ts?: string | null;
  backdate_reason?: string | null;
  corrects?: string | null;
  author_name?: string | null;
}

export interface GenerateResult { ai_status: SummaryStatus; message: string | null; summary: SummaryVersion | null }
export interface StatusResult { incident: Incident; summary_status: SummaryStatus }
