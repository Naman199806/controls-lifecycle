/** Shapes of the selection API (services/api/src/api/routes/selection.py).
 *  Hand-mirrored until api.main registers the router and contracts/openapi.json carries them
 *  (see PR integration notes); then these become aliases of the generated schema types. */

export type Output = "pnp" | "npn" | "push_pull" | "io_link" | "analog_current" | "analog_voltage" | "relay";
export type IpRating = "IP65" | "IP66" | "IP67" | "IP68" | "IP69K";

/** Every field optional; only stated fields are checked. */
export interface Requirement {
  sensing?: string | null;
  clear_objects?: boolean | null;
  sensing_range_mm?: number | null;
  object_speed_m_s?: number | null;
  object_gap_mm?: number | null;
  max_response_ms?: number | null;
  output?: Output | null;
  supply_type?: "DC" | "AC" | null;
  supply_v?: number | null;
  connector?: string | null;
  ip_rating?: IpRating | null;
  washdown?: boolean | null;
  ambient_min_c?: number | null;
  ambient_max_c?: number | null;
  mounting?: string | null;
}
export type RequirementField = keyof Requirement;

export interface SelectionOptions {
  policy_version: string;
  catalog_version: string;
  synthetic_catalog: boolean;
  part_count: number;
  fields: string[];
  sensing: string[];
  outputs: string[];
  connectors: string[];
  ip_ratings: string[];
  mountings: string[];
  supply_types: string[];
}

export interface FieldProposal { name: string; value: boolean | number | string; quote: string; origin: "ai" | "rule" }
export interface DroppedField { name: string; value: string; reason: string }

export interface RequirementProposal {
  text: string;
  requirement: Requirement;
  fields: FieldProposal[];
  dropped: DroppedField[];
  ai_status: "used" | "failed" | "not_configured";
  model?: string | null;
  label: string;
  note: string;
}

export interface SpecCheck {
  field: string;
  label: string;
  kind: "hard" | "soft";
  passed: boolean;
  required: string;
  actual: string;
  points: number;
  max_points: number;
  spec_field: string;
  source: string;
}

export interface Derived { field: string; value: number; text: string; source: string }

export interface PartResult {
  catalog_number: string;
  manufacturer: string;
  description: string;
  category: string;
  principle: string;
  meets_spec: boolean;
  checks: SpecCheck[];
  score: number;
  max_score: number;
  on_shelf_qty: number;
  shelf_locations: string[];
  installed_on: string[];
  lifecycle_status: string;
  lifecycle_source: string;
  lifecycle_from: "plant record" | "datasheet";
  lead_time_days: number | null;
  why: string[];
  flags: string[];
  source: string;
}

export interface Excluded {
  catalog_number: string;
  manufacturer: string;
  description: string;
  failed: SpecCheck[];
  on_shelf_qty: number;
  lifecycle_status: string;
  lifecycle_from: "plant record" | "datasheet";
  source: string;
}

export interface SelectionResult {
  policy_version: string;
  catalog_version: string;
  synthetic_catalog: boolean;
  requirement: Requirement;
  effective: Requirement;
  derived: Derived[];
  best: PartResult[];
  others: PartResult[];
  on_shelf: string[];
  excluded: Excluded[];
  counts: { checked: number; meets_spec: number; excluded: number };
  note: string;
  plant_id: string | null;
  plant_name: string | null;
}

export interface SelectionPlant { id: string; name: string }
