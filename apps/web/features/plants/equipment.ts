/**
 * Machine categories for the whole plant (PLC cells, robots, compressors, CNC, tools, instruments).
 *
 * Labels mirror data/taxonomy/equipment.yml (a test keeps them in step). The v3 API's MachineOut has no
 * `category`/`oem`/`model` yet, so they are read defensively: until it does, API machines show no
 * category. A whole machine's lifecycle status comes from a small synthetic table in mock mode only,
 * labelled "Demo lifecycle data" wherever shown. Display only: nothing here says a part is compatible.
 */
import type { LifecycleStatus } from "../../components/ui/primitives";
import type { Machine } from "../../lib/types";

export const MACHINE_CATEGORIES = {
  plc_cell: "PLC / controls cell",
  robot_cell: "Robot cell",
  vision_system: "Vision system",
  motion_drive: "Motor, drive or servo system",
  compressor: "Air compressor or dryer",
  pump: "Pump",
  hydraulic_unit: "Hydraulic power unit",
  pneumatics: "Pneumatic system",
  hvac_chiller: "HVAC, chiller or cooling tower",
  boiler: "Boiler or steam system",
  electrical_distribution: "Switchgear, MCC or UPS",
  cnc_machine: "CNC machine tool",
  servo_press: "Press",
  injection_molding: "Injection molding machine",
  ultrasonic_welder: "Ultrasonic welder",
  welding: "Welding equipment",
  powder_coating: "Painting or powder coating",
  packaging: "Packaging machine",
  conveyor: "Conveyor",
  material_handling: "Material handling or lifting",
  power_tools: "Industrial power tools and fastening",
  test_measurement: "Test, measurement or precision instrument",
  lab_instrument: "Lab instrument",
  other: "Other",
} as const;

export type MachineCategory = keyof typeof MACHINE_CATEGORIES;
export type CategoryFilter = MachineCategory | "all";
export type CategoryGroup = "controls" | "robot" | "utilities" | "production" | "tools" | "instruments" | "other";

/** Which simple icon a category gets. */
export const CATEGORY_GROUP: Record<MachineCategory, CategoryGroup> = {
  plc_cell: "controls", vision_system: "controls", motion_drive: "controls", electrical_distribution: "controls",
  robot_cell: "robot", material_handling: "robot",
  compressor: "utilities", pump: "utilities", hydraulic_unit: "utilities", pneumatics: "utilities",
  hvac_chiller: "utilities", boiler: "utilities",
  cnc_machine: "production", servo_press: "production", injection_molding: "production", ultrasonic_welder: "production",
  welding: "production", powder_coating: "production", packaging: "production", conveyor: "production",
  power_tools: "tools",
  test_measurement: "instruments", lab_instrument: "instruments",
  other: "other",
};

const ORDER = Object.keys(MACHINE_CATEGORIES) as MachineCategory[];

/** Optional fields the store has (migration 0002/0015) but MachineOut does not expose yet. */
export interface EquipmentFields { category?: string | null; oem?: string | null; model?: string | null }
export type EquipmentMachine = Machine & EquipmentFields;

function isCategory(v: string): v is MachineCategory {
  return Object.prototype.hasOwnProperty.call(MACHINE_CATEGORIES, v);
}

export function toCategory(v: string | null | undefined): MachineCategory | null {
  const c = (v ?? "").trim().toLowerCase();
  return c && isCategory(c) ? c : null;
}

export function categoryOf(m: Machine): MachineCategory | null {
  return toCategory((m as EquipmentMachine).category);
}

export function categoryLabel(c: MachineCategory): string {
  return MACHINE_CATEGORIES[c];
}

export function categoriesPresent(cats: (string | null | undefined)[]): MachineCategory[] {
  const seen = new Set(cats.map(toCategory).filter((c): c is MachineCategory => c != null));
  return ORDER.filter((c) => seen.has(c));
}

export function matchesCategory(c: MachineCategory | null, filter: CategoryFilter): boolean {
  return filter === "all" || c === filter;
}

export interface AssetLifecycle { manufacturer: string | null; model: string; status: LifecycleStatus; description: string | null }

/**
 * Synthetic demo data (mock mode only), keyed by machine model. A whole machine is a catalog part of
 * category `equipment`, so with the API it gets a lifecycle record like a module does.
 */
const DEMO_EQUIPMENT: Record<string, { status: LifecycleStatus; description: string }> = {
  "GA37": { status: "active_mature", description: "Oil-injected rotary screw compressor" },
  "R-2000iC/165F": { status: "active", description: "Six-axis industrial robot" },
  "VF-2": { status: "active", description: "Vertical machining center" },
  "Tensor ST": { status: "unknown", description: "Electric nutrunner system" },
  "Crysta-Apex S": { status: "active", description: "Coordinate measuring machine" },
};

/** The machine's own lifecycle (as a whole unit), or null when it has no model to look up. */
export function assetLifecycle(m: Machine, demo: boolean): AssetLifecycle | null {
  const e = m as EquipmentMachine;
  const model = e.model?.trim();
  if (!model) return null;
  const hit = demo ? DEMO_EQUIPMENT[model] : undefined;
  return { manufacturer: e.oem ?? null, model, status: hit?.status ?? "unknown", description: hit?.description ?? null };
}
