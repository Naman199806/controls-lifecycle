/**
 * Spares recommendation API shapes. They mirror the pydantic models in
 * services/api/src/api/routes/spares.py and packages/rules/src/rules/spares.py.
 * Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once main.py registers the
 * router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type SparePriority = "critical" | "high" | "medium" | "low" | "covered";

export interface SpareRecommendation {
  /** Display form with series, e.g. "1756-L61/B". */
  catalog_number: string;
  base_catalog_number: string;
  series: string | null;
  vendor: string;
  description: string | null;
  installed_qty: number;
  machines: number;
  max_criticality: number | null;
  lifecycle_status: string;
  lifecycle_source_url: string | null;
  last_time_buy: string | null;
  failures: number;
  /** Exact matches only (same catalog number and series). */
  on_shelf: number;
  /** Stock in another series: never counted as a spare. */
  mismatch_on_shelf: number;
  target_qty: number;
  shortfall: number;
  priority: SparePriority;
  priority_points: number;
  action: string;
  /** Each reason ends with "(source: ...)". */
  reasons: string[];
  /** A device using this part; its migration plan is where replacements are judged. */
  migration_device_id: string | null;
}

export interface SparesTotals {
  lines: number;
  installed: number;
  on_shelf: number;
  target: number;
  shortfall: number;
  by_priority: Record<SparePriority, number>;
}

export interface SparesRecommendations {
  plant_id: string;
  plant_name: string;
  items: SpareRecommendation[];
  totals: SparesTotals;
  policy_version: string;
  as_of: string;
  next_cursor: string | null;
  note: string;
}

export interface SparePlant { id: string; name: string }

export type PriorityFilter = "all" | "short" | SparePriority;
export type LifecycleFilter = "all" | "at_risk" | "active" | "active_mature" | "end_of_life" | "discontinued" | "unknown";

export interface SpareFilters {
  priority: PriorityFilter;
  lifecycle: LifecycleFilter;
  query: string;
}
