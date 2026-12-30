/** Live plant connections (brief 113). Shapes mirror services/api/src/api/routes/connections.py. */
export type ConnectionKind = "opcua" | "mqtt" | "sql" | "pi" | "canary" | "mes_rest" | "mes_sql" | "plc";
export type ConnectionStatus = "draft" | "tested" | "mapped" | "on" | "off";
export type SignalRole = "run_state" | "good_count" | "reject_count" | "fault_code" | "speed";

export interface Connection {
  id: string;
  line_id: string;
  line_name: string | null;
  kind: ConnectionKind;
  endpoint_label: string;
  status: ConnectionStatus;
  last_seen: string | null;
  health: Record<string, unknown>;
  automation: { open_incident_on_fault: boolean };
  mapped: number;
  browsed: number;
  created_at: string;
  collector_config: string;
}

export interface BrowseItem { address: string; name: string | null }
export interface Suggestion {
  address: string; name: string; role: SignalRole; machine_id: string | null; machine_name: string | null; why: string;
  confirmed: boolean;
}
export interface BrowseResult { items: BrowseItem[]; suggestions: Suggestion[]; machines: { id: string; name: string }[] }

export interface MapItem {
  address: string; machine_id: string; machine_name?: string | null; role: SignalRole; params: Record<string, unknown>;
  last_value?: string | null; last_seen?: string | null;
}

export interface PreviewEvent {
  machine_id: string; machine_name: string | null; state: "running" | "stopped" | "faulted" | "idle";
  start: string; end: string; minutes: number; reason_code: string | null; reason_text: string | null; planned: boolean;
  refs: string[];
}
export interface PreviewMachine {
  machine_id: string; machine_name: string | null; availability: number | null; performance: number | null;
  quality: number | null; oee: number | null; good: number; reject: number; downtime_minutes: number;
  planned_minutes: number; mtbf_minutes: number | null; mttr_minutes: number | null; failures: number;
  avg_speed: number | null; formula: Record<string, string>;
}
export interface Preview {
  start: string; end: string; window_minutes: number; signals: number; events: PreviewEvent[];
  machines: PreviewMachine[]; warnings: string[]; source: string;
}

export interface SignalHealth {
  address: string; role: string; machine_name: string | null; last_value: string | null; last_seen: string | null;
  stale: boolean; status?: string | null;
}
export interface Health {
  status: "ok" | "degraded" | "down"; collector: string | null; last_seen: string | null; stale: string[];
  gaps: { address: string; start: string; end: string; minutes: number }[]; clock_drift_seconds: number | null;
  buffered: number | null; warnings: string[]; alert: string | null; signals: SignalHealth[];
}
/** One mapped counter (brief 382): where it was found to start again, and what a person set. */
export interface Counter {
  address: string; machine_id: string; machine_name: string | null; role: string; data_type: string | null;
  set_limit: number | null; reset_by_hand: boolean; found_limit: number | null; seen: number; last_at: string | null;
}
export interface CounterSetting { address: string; limit: number | null; reset_by_hand: boolean }

export interface ConnEvent { kind: string; detail: Record<string, unknown>; at: string }

/** Tags that map themselves (brief 281): suggestions read from the PLC program, with the evidence for each. */
export type ProgramRole = "run_state" | "good_count" | "fault_code" | "cycle_complete" | "e_stop";
export interface ProgramEvidence { kind: string; text: string; source: string }
export interface ProgramCandidate {
  address: string; tag: string; role: ProgramRole; score: number; evidence: ProgramEvidence[];
  data_type: string | null; polarity: "true_means_ok" | "true_means_stopped" | null; notes: string[];
}
export interface ProgramMachine {
  machine: string; machine_id: string | null; machine_name: string | null;
  roles: Partial<Record<ProgramRole, ProgramCandidate[]>>;
}
export interface ProgramSuggestions { source: string; machines: ProgramMachine[]; warnings: string[] }
/** The 10-minute live check per machine and role. */
export type CheckStatus = "confirmed" | "flagged" | "insufficient" | "no_data";
export interface RoleCheck { status: CheckStatus; reasons: string[] }
export type MachineChecks = Record<string, { status: CheckStatus; roles: Partial<Record<ProgramRole, RoleCheck>> }>;
