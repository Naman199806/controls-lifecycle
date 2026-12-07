// Mirrors the Ingest API response contract (tasks/04-ingest-api.md, services/api README).
// Device fields mirror parser.l5x.Device.

export type SourceType = "l5x" | "aml" | "csv";

export interface Controller {
  name: string;
  processor_type: string | null;
  firmware: string | null;
}

export interface Device {
  name: string;
  catalog_number: string;
  series: string | null;
  raw_catalog_number: string;
  vendor: string;
  firmware: string | null;
  parent: string | null;
  slot: number | null;
  address: string | null;
  keying: string | null;
  inhibited: boolean;
  is_controller: boolean;
}

export interface IngestResult {
  source_type: SourceType;
  controller: Controller;
  devices: Device[];
  warnings: string[];
}

// ---- API contract v2 (tasks/api-contract-v2.md) ----

export interface StoreroomItem {
  catalog_number: string;
  series: string | null;
  raw_catalog_number: string;
  description: string | null;
  manufacturer: string | null;
  qty_on_hand: number;
  bin_location: string | null;
  min_qty: number | null;
  unit_cost: string | null; // string decimal
}

export type MatchType = "exact" | "series_mismatch" | "no_spare";

export interface Match {
  device_name: string;
  catalog_number: string;
  series: string | null;
  match_type: MatchType;
  qty_available: number;
  bins: string[];
  mismatch_series: string[];
  mismatch_qty: number;
  mismatch_bins: string[];
}

export interface StoreroomImportResult {
  items: StoreroomItem[];
  rejected: { row: number; reason: string }[];
}

export interface NameplateProposal {
  manufacturer: string | null;
  catalog_number: string | null;
  catalog_number_normalized: string | null;
  series: string | null;
  product_type: string | null;
  serial_number: string | null;
  firmware: string | null;
  voltage: string | null;
  current: string | null;
  frequency: string | null;
  date_code: string | null;
  confidence: Record<string, number>;
  overall_confidence: number | null;
  unreadable_fields: string[];
  notes: string[];
}

export interface CopilotAnswer {
  text: string;
  citations: string[];
  tool_calls_made: string[];
}

export interface ChatTurn {
  role: "user" | "assistant";
  text: string;
}
