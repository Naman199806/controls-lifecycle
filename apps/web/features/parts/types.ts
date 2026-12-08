/**
 * Part availability API shapes. They mirror the pydantic models in services/api/src/api/routes/availability.py
 * (POST /parts/availability). Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once
 * main.py registers the router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export interface ShelfLocation {
  storeroom_id: string;
  storeroom_name: string;
  plant_id: string | null;
  plant_name: string | null;
  bin: string | null;
  quantity: number;
  min_qty: number | null;
}

export interface OtherPlantStock {
  /** null: a storeroom not assigned to any plant. */
  plant_id: string | null;
  plant_name: string | null;
  quantity: number;
  storerooms: string[];
}

export interface InstalledOn {
  machine_id: string;
  machine_name: string;
  plant_id: string;
  plant_name: string;
  count: number;
  /** Devices of this part on the machine (first 20): each has a rule verdict on its device page. */
  device_ids: string[];
}

export interface PartLifecycle {
  status: "active" | "active_mature" | "end_of_life" | "discontinued" | "unknown";
  label: string;
  /** The confirmed record's source; null when unknown. */
  source_url: string | null;
  checked_on: string | null;
  last_time_buy: string | null;
  manufacturer: string | null;
}

export interface PartAvailabilityItem {
  /** As asked. */
  catalog_number: string;
  base_catalog_number: string;
  series: string | null;
  /** Where it is, for this plant (every plant when none given). Only rows with stock. */
  on_shelf: ShelfLocation[];
  on_shelf_total: number;
  other_plants: OtherPlantStock[];
  /** Same base number, another series: never counted. */
  other_series_on_shelf: number;
  installed_on: InstalledOn[];
  installed_total: number;
  lifecycle: PartLifecycle;
  spare_policy: { min_qty: number | null; max_qty: number | null; source: string } | null;
  lead_time: { days: number; source: string } | null;
  /** "3 in Storeroom A (bin 12)" or "None in stock: 10-day lead time". */
  summary: string;
  /** "2 at Akron plant". */
  other_plants_summary: string | null;
}

export interface PartAvailabilityResponse {
  plant_id: string | null;
  plant_name: string | null;
  items: PartAvailabilityItem[];
  note: string;
}

/** Where a part is shown; deep links carry it so the next screen knows where the user came from. */
export type PartContext = "selection" | "troubleshoot" | "retrofit" | "cad" | "proposal" | "manual" | "device" | "spares";
