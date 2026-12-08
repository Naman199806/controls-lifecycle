/** Dashboard roll-up: pure, so the counts and the "top risks" order are unit-tested. */
import { LIFECYCLE_SEVERITY, type LifecycleStatus } from "../ui/lifecycle";

export type SpareState = "exact" | "series_mismatch" | "no_spare";

/** A row of the risk list: a part (device) of a machine, or a whole machine scored as one unit. */
export interface DeviceRow {
  /** Defaults to "part". A "machine" row is the machine itself: name = machine name, catalogNumber = model. */
  kind?: "machine" | "part";
  name: string;
  catalogNumber: string;
  vendor: string | null;
  machineId: string;
  machineName: string;
  lifecycle: LifecycleStatus;
  /** null when the storeroom coverage could not be read (always null for a machine row). */
  spare: SpareState | null;
  /** Deterministic risk score 0-100, null when scoring failed. */
  score: number | null;
  /** Machine rows: the machine category key (data/taxonomy/equipment.yml). */
  category?: string | null;
}

export interface DashboardSummary {
  /** Parts (devices). endOfLife / discontinued / noSpare count parts only. */
  devices: number;
  endOfLife: number;
  discontinued: number;
  noSpare: number;
  machines: number;
  /** Machines with their own (whole-machine) score, and how many of those are End of Life / Discontinued. */
  machinesScored: number;
  machineEndOfLife: number;
  machineDiscontinued: number;
  /** Machines and parts together, highest risk first. */
  top: DeviceRow[];
}

export const TOP_RISKS = 5;

/** Highest score first; ties broken by lifecycle severity, then no spare, then name (stable, deterministic). */
export function compareRisk(a: DeviceRow, b: DeviceRow): number {
  const s = (b.score ?? -1) - (a.score ?? -1);
  if (s) return s;
  const l = LIFECYCLE_SEVERITY[b.lifecycle] - LIFECYCLE_SEVERITY[a.lifecycle];
  if (l) return l;
  const n = Number(b.spare === "no_spare") - Number(a.spare === "no_spare");
  if (n) return n;
  return a.name.localeCompare(b.name, undefined, { numeric: true }) || a.machineId.localeCompare(b.machineId);
}

/** `rows` are parts; `machineRows` are whole-machine scores (one per machine that has its own score). */
export function summarize(rows: DeviceRow[], machines: number, top = TOP_RISKS, machineRows: DeviceRow[] = []): DashboardSummary {
  const owned = machineRows.map((r) => ({ ...r, kind: "machine" as const }));
  return {
    devices: rows.length,
    endOfLife: rows.filter((r) => r.lifecycle === "end_of_life").length,
    discontinued: rows.filter((r) => r.lifecycle === "discontinued").length,
    noSpare: rows.filter((r) => r.spare === "no_spare").length,
    machines,
    machinesScored: owned.length,
    machineEndOfLife: owned.filter((r) => r.lifecycle === "end_of_life").length,
    machineDiscontinued: owned.filter((r) => r.lifecycle === "discontinued").length,
    top: [...rows, ...owned].sort(compareRisk).slice(0, top),
  };
}
