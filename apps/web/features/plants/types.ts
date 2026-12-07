/**
 * TEMPORARY: hand-written from tasks/api-contract-v3.md until brief 29 lands the plant routes in
 * contracts/openapi.json. Then run `npm run gen:api` and replace these with lib/api/schema.d.ts types.
 */
import type { Device } from "@/lib/types";

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface Plant {
  id: string;
  name: string;
  site_code: string | null;
  created_at: string;
}

export interface Line {
  id: string;
  plant_id: string;
  name: string;
}

/** Values of the machine.category check constraint (db/migrations/0002). */
export const MACHINE_CATEGORIES = [
  "plc_cell", "servo_press", "ultrasonic_welder", "powder_coating",
  "robot_cell", "vision_system", "conveyor", "other",
] as const;
export type MachineCategory = (typeof MACHINE_CATEGORIES)[number];

export const CATEGORY_LABELS: Record<MachineCategory, string> = {
  plc_cell: "PLC cell",
  servo_press: "Servo press",
  ultrasonic_welder: "Ultrasonic welder",
  powder_coating: "Powder coating",
  robot_cell: "Robot cell",
  vision_system: "Vision system",
  conveyor: "Conveyor",
  other: "Other",
};

export interface Machine {
  id: string;
  line_id: string;
  name: string;
  oem: string | null;
  model: string | null;
  serial_number: string | null;
  category: MachineCategory;
  /** 1 (low) to 5 (line stops). */
  criticality: number | null;
}

export interface MachineIn {
  name: string;
  oem?: string;
  model?: string;
  serial_number?: string;
  category?: MachineCategory;
  criticality?: number;
}

export interface StoredDevice {
  id: string;
  machine_id: string;
  device: Device;
  first_seen_at: string;
  last_seen_at: string;
  source_document_id: string | null;
}

export interface Storeroom {
  id: string;
  plant_id: string;
  name: string;
}

export interface MachineIngestResult {
  document_id: string;
  devices_upserted: number;
  warnings: string[];
}
