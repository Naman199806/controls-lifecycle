/**
 * Spares per line (brief 198): parts list per machine, stock per plant, line coverage, low stock, reservations.
 * Shapes mirror services/api/src/api/routes/spares_book.py. Swap for the generated types once main.py registers the router.
 */
export interface BookLine { id: string; name: string; plant_id: string }
export interface BookMachine { id: string; name: string; line_id: string; criticality: number | null }

export type PartSource = "manual" | "csv" | "recommendation";

export interface MachinePart {
  id: string;
  machine_id: string;
  vendor: string;
  /** As typed, e.g. 1756-L61/B. */
  catalog_number: string;
  base_catalog_number: string;
  series: string | null;
  description: string | null;
  qty_installed: number;
  critical: boolean;
  source: PartSource;
}

export interface PartIn {
  catalog_number: string;
  vendor?: string;
  description?: string | null;
  qty_installed?: number;
  critical?: boolean;
  source?: "manual" | "recommendation";
}

export interface WhereUsed { machine_id: string; machine_name: string; line_id: string; line_name: string; qty_installed: number; critical: boolean }

export interface StockRow {
  id: string;
  plant_id: string;
  vendor: string;
  catalog_number: string;
  base_catalog_number: string;
  series: string | null;
  description: string | null;
  on_hand: number;
  reserved: number;
  available: number;
  min_qty: number;
  max_qty: number | null;
  bin: string | null;
  unit_cost: string | null;
  lead_time_days: number | null;
  low: boolean;
  reorder_qty: number;
  updated_at: string;
}

export interface StockIn {
  catalog_number: string;
  on_hand?: number | null;
  min_qty?: number | null;
  max_qty?: number | null;
  clear_max?: boolean;
  bin?: string | null;
  unit_cost?: string | number | null;
  lead_time_days?: number | null;
  vendor?: string | null;
  description?: string | null;
}

export interface Gap {
  catalog_number: string;
  vendor: string;
  machines: string[];
  installed: number;
  available: number;
  needed: number;
  criticality: number | null;
  lifecycle_status: string;
  lead_time_days: number | null;
  /** Each reason ends with "(source: ...)". */
  reasons: string[];
}

export interface Coverage { line_id: string; line_name: string; covered: number; total: number; gaps: Gap[]; note: string }

export interface Reservation {
  id: string;
  stock_id: string;
  plant_id: string;
  catalog_number: string;
  series: string | null;
  bin: string | null;
  work_order_ref: string;
  qty: number;
  status: "reserved" | "released" | "consumed";
  created_at: string;
  closed_at: string | null;
}

export interface Movement { kind: string; delta: number; on_hand_after: number; work_order_ref: string | null; note: string | null; created_at: string }

export interface ImportResult { written: number; rejected: { row: number; reason: string }[] }
