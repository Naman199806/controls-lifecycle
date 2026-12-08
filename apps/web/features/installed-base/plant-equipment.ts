/**
 * Plant equipment for the installed base: every categorized machine that is not a PLC cell (compressors,
 * robots, CNC, tools, instruments...), with its own lifecycle as a whole unit. PLC cells are listed by
 * device from the project export instead. Display and sorting only; nothing here decides compatibility.
 */
import type { LifecycleStatus } from "../../components/ui/primitives";
import type { Machine } from "../../lib/types";
import { STATUS_RANK } from "../risk/lifecycle";
import {
  assetLifecycle, categoriesPresent, categoryLabel, categoryOf, matchesCategory, type CategoryFilter, type MachineCategory,
} from "../plants/equipment";

export interface EquipmentEntry { machine: Machine; line: string; plant: string }

export interface EquipmentRow {
  id: string;
  name: string;
  category: MachineCategory;
  line: string;
  plant: string;
  manufacturer: string | null;
  model: string | null;
  description: string | null;
  status: LifecycleStatus;
  criticality: number | null;
}

export function buildEquipmentRows(entries: EquipmentEntry[], demo: boolean): EquipmentRow[] {
  const rows: EquipmentRow[] = [];
  for (const { machine, line, plant } of entries) {
    const category = categoryOf(machine);
    if (!category || category === "plc_cell") continue;
    const asset = assetLifecycle(machine, demo);
    rows.push({
      id: machine.id, name: machine.name, category, line, plant,
      manufacturer: asset?.manufacturer ?? null, model: asset?.model ?? null, description: asset?.description ?? null,
      status: asset?.status ?? "unknown", criticality: machine.criticality ?? null,
    });
  }
  return rows.sort((a, b) =>
    STATUS_RANK[b.status] - STATUS_RANK[a.status] || (b.criticality ?? 0) - (a.criticality ?? 0) ||
    a.name.localeCompare(b.name, undefined, { numeric: true }));
}

/** Categories to offer in the filter: what is present, plus PLC cells when the project has devices. */
export function categoryOptions(rows: EquipmentRow[], hasPlcDevices: boolean): MachineCategory[] {
  return categoriesPresent([hasPlcDevices ? "plc_cell" : null, ...rows.map((r) => r.category)]);
}

export function filterEquipment(rows: EquipmentRow[], category: CategoryFilter, needle: string): EquipmentRow[] {
  const q = needle.trim().toLowerCase();
  return rows.filter((r) => matchesCategory(r.category, category) &&
    (!q || [r.name, r.manufacturer, r.model, r.line, r.plant, categoryLabel(r.category)].some((v) => v?.toLowerCase().includes(q))));
}
