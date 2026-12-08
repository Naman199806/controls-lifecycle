/**
 * GET /machines/{id}/fixes?code= (services/api/src/api/routes/bulletins.py, brief 108). Swap for
 * `components["schemas"]["FixesOut"]` once main.py registers the router and the OpenAPI is regenerated.
 */
export type FixTier = "oem" | "plant" | "manual";

export interface RankedFix {
  position: number;
  tier: FixTier;
  kind: "oem_fault_code" | "plant_fix" | "manual_page";
  title: string;
  detail: string | null;
  /** Why it ranks there (rules.fault_rank). */
  reason: string;
  source: string;
  ref: string;
  origin: "oem" | "rule" | "ai" | null;
  document_id: string | null;
  page: number | null;
  quote: string | null;
  times_fixed: number;
  last_fixed_on: string | null;
  incident_ids: string[];
}

export interface FixSop { id: string; title: string; kind: string; fault_code: string | null; version: number; same_code: boolean }

export interface Bulletin {
  id: string;
  source: "oem" | "import" | "manual";
  oem_publication_id: string | null;
  oem: string;
  model: string | null;
  title: string;
  summary: string | null;
  action: string | null;
  url: string | null;
  severity: "info" | "advisory" | "urgent";
  published_on: string | null;
  firmware_fix: string | null;
  part_numbers: string[];
  fault_codes: string[];
  alert_text: string;
  created_at: string;
}

export interface BulletinAlert {
  id: string;
  machine_id: string;
  machine_name: string;
  line_id: string | null;
  matched_on: "model" | "part";
  catalog_number: string | null;
  device_id: string | null;
  alert_text: string;
  status: "open" | "acknowledged" | "dismissed";
  decided_at: string | null;
  created_at: string;
  bulletin: Bulletin;
}

export interface Fixes {
  machine_id: string;
  code: string | null;
  items: RankedFix[];
  counts: Record<FixTier, number>;
  sops: FixSop[];
  bulletins: BulletinAlert[];
  policy_version: string;
  source: string;
  label: string;
}
