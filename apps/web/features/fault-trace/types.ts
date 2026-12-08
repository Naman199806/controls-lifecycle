/** Shapes of the fault-trace API (services/api/src/api/routes/fault_trace.py; rules.fault_trace).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

export type MatchMethod = "alarm_map" | "tag_description" | "rung_comment" | "tag_name" | "fault_text" | "array_index";
export type Freshness = "current" | "stale" | "missing" | "not_live" | "literal";
export type Effect = "causing" | "blocking" | "stale" | "unknown";
export type TraceStatus = "ok" | "ambiguous" | "no_match" | "logic_not_imported";

export interface TagMatch {
  tag: string;
  method: MatchMethod;
  evidence: string;
  rank: number;
  citation: string | null;
  also: string[];
}

export interface Operand {
  text: string;
  tag: string | null;
  member: string;
  member_note: string | null;
  description: string | null;
  data_type: string | null;
  alias_chain: string[];
  address: string | null;
  module: string | null;
  module_description: string | null;
  catalog_number: string | null;
  vendor: string | null;
  slot: number | null;
  preset: number | null;
  literal: number | null;
  system: boolean;
  value: number | null;
  value_ts: string | null;
  freshness: Freshness;
}

export interface RungNode {
  kind: "instr" | "branch";
  id: number | null;
  mnemonic: string | null;
  operands: Operand[];
  legs: RungNode[][];
  role: "condition" | "target" | "output" | "other" | "branch";
  passes: boolean | null;
}

export interface Condition {
  instr_id: number | null;
  mnemonic: string;
  kind: "contact" | "timer_bit" | "one_shot" | "compare";
  negated: boolean;
  operands: Operand[];
  text: string;
  passes: boolean | null;
  effect: Effect;
  note: string | null;
}

export interface RungTrace {
  citation: string;
  program: string;
  routine: string;
  kind: "rung" | "line";
  number: number;
  comment: string | null;
  text: string;
  role: string;
  instruction: string | null;
  operand: string;
  tree: RungNode[];
  conditions: Condition[];
  energized: boolean | null;
  evaluable: boolean;
  note: string | null;
  feeds: string | null;
  depth: number;
}

export interface AccessRef {
  citation: string;
  role: string;
  instruction: string | null;
  operand: string;
  comment: string | null;
}

export interface PartLink {
  module: string;
  catalog_number: string | null;
  vendor: string | null;
  device_id: string | null;
  effect: Effect;
}

export interface PartRef {
  module: string;
  catalog_number: string | null;
  vendor: string | null;
  slot: number | null;
  module_description: string | null;
  addresses: string[];
  tags: string[];
  effect: Effect;
}

export interface LiveSummary {
  connected: boolean;
  evaluated_at: string;
  stale_after_s: number;
  current: number;
  stale: number;
  missing: number;
}

export interface FaultTrace {
  policy_version: string;
  sources: string[];
  fault_code: string;
  status: TraceStatus;
  message: string;
  controller: string | null;
  matches: TagMatch[];
  tag: string | null;
  tag_view: Operand | null;
  fault_active: boolean | null;
  setters: RungTrace[];
  resetters: RungTrace[];
  upstream: RungTrace[];
  readers: AccessRef[];
  parts: PartRef[];
  live: LiveSummary;
  watch_tags: string[];
  machine_id: string;
  machine_name: string;
  formats: string[];
  alarm_map_available: boolean;
  part_links: PartLink[];
  snapshot: Record<string, unknown>;
  read_only_note: string;
}

export interface WatchResult {
  machine_id: string;
  available: boolean;
  reason: string;
  ttl_minutes: number;
  tags: string[];
  expires_at: string | null;
  message: string;
}

export interface SafetyNote { key: string; text: string; source: string }

export interface Explanation {
  machine_id: string;
  fault_code: string;
  tag: string | null;
  label: string;
  ai_status: "ok" | "not_configured" | "invalid_output" | "nothing_to_explain";
  summary: string;
  right_now: string;
  checks: string[];
  citations: string[];
  safety: SafetyNote[];
  dropped: number;
}

/** Brief 90's POST /parts/availability, only the fields this screen shows. Until brief 90 is on main the call
 *  may 404: the parts panel then shows the catalog number and links without stock. After the merge, swap this
 *  for brief 90's shared PartAvailability component (integration note). */
export interface PartAvailability {
  catalog_number: string;
  on_shelf_total: number;
  summary: string;
  lifecycle: { status: string; label: string; source_url: string | null };
}
