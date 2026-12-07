/** Dashboard roll-up: pure, so the counts and the "top risks" order are unit-tested. */
import { LIFECYCLE_SEVERITY, type LifecycleStatus } from "../ui/lifecycle";

export type SpareState = "exact" | "series_mismatch" | "no_spare";

export interface DeviceRow {
  name: string;
  catalogNumber: string;
  vendor: string | null;
  machineId: string;
  machineName: string;
  lifecycle: LifecycleStatus;
  /** null when the storeroom coverage could not be read. */
  spare: SpareState | null;
  /** Deterministic risk score 0-100, null when scoring failed. */
  score: number | null;
}

export interface DashboardSummary {
  devices: number;
  endOfLife: number;
  discontinued: number;
  noSpare: number;
  machines: number;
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

export function summarize(rows: DeviceRow[], machines: number, top = TOP_RISKS): DashboardSummary {
  return {
    devices: rows.length,
    endOfLife: rows.filter((r) => r.lifecycle === "end_of_life").length,
    discontinued: rows.filter((r) => r.lifecycle === "discontinued").length,
    noSpare: rows.filter((r) => r.spare === "no_spare").length,
    machines,
    top: [...rows].sort(compareRisk).slice(0, top),
  };
}
