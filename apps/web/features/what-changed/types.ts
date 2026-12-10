/**
 * What changed this week, and why (brief 157). These mirror the pydantic models in
 * services/api/src/api/routes/what_changed.py and packages/rules/src/rules/what_changed.py. Swap them for
 * `components["schemas"]["WhatChanged…"]` from lib/api/schema.d.ts once main.py registers the router and
 * contracts/openapi.json is regenerated.
 */
export type WhatChangedDriverKind = "fault_code" | "plc_change" | "part_swap" | "new_shift" | "new_product";
export type WhatChangedMetric = "downtime" | "mttr" | "repeat_stops" | "machine_stops" | "fault_stops";

export interface WhatChangedDriver {
  kind: WhatChangedDriverKind;
  ref: string;
  at: string;
  day: string;
  machine: string | null;
  fault_code: string | null;
  text: string;
  rule: string;
  rungs: number[];
  citations: string[];
  by: string | null;
  part: string | null;
}

export interface WhatChangedChange {
  key: string;
  scope: "line" | "machine" | "fault";
  metric: WhatChangedMetric;
  label: string;
  unit: string;
  machine: string | null;
  fault_code: string | null;
  before: number;
  after: number;
  delta: number;
  pct: number | null;
  direction: "up" | "down";
  stops_before: number;
  stops_after: number;
  rise_at: string;
  why_counted: string;
  headline: string;
  drivers: WhatChangedDriver[];
  no_driver: string | null;
  refs: string[];
}

export interface WhatChangedWindow { start: string; end: string; days: number }

export interface WhatChangedCardText { text: string; change_key: string | null; driver_refs: string[]; label: string }

export interface WhatChangedResult {
  line: string;
  as_of: string;
  week: WhatChangedWindow;
  baseline: WhatChangedWindow;
  stops_week: number;
  stops_baseline: number;
  excluded_missing_end: number;
  changes: WhatChangedChange[];
  card: WhatChangedCardText;
  thresholds: string;
  method_version: string;
  method_source: string;
}

export interface WhatChangedSource {
  key: "stops" | "plc_changes" | "part_swaps" | "runs" | "members";
  label: string;
  rows: number;
  note: string | null;
}

export interface WhatChanged {
  line_id: string;
  line: string;
  plant: string;
  stops_from: "stops" | "work_orders" | "none";
  stops_from_label: string;
  result: WhatChangedResult;
  machine_ids: Record<string, string>;
  sources: WhatChangedSource[];
  empty: string | null;
  read_only_note: string;
}

export interface WhatChangedPhrase {
  line_id: string;
  label: string;
  ai_status: string;
  text: string;
  rule_text: string;
  cites: string[];
  dropped: number;
}
