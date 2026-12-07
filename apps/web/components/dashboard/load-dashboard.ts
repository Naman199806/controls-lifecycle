/**
 * Reads the dashboard from the existing plant, coverage, risk and review services (read-only).
 * Offline they run on their own mock modules, so this file has no mock branch except lifecycle.
 */
import { API_CONFIGURED, scoreRisk } from "@/lib/api";
import { listLines, listMachineDevices, listMachines, listPlants, machineCoverage } from "@/features/plants/api";
import { listPending } from "@/features/review/api";
import type { Machine, Match, RiskItemIn, StoredDevice } from "@/lib/types";
import { demoLifecycle } from "./demo-lifecycle";
import { summarize, type DashboardSummary, type DeviceRow } from "./summarize";

/** Bounded walk: a home page must not fan out without limit on a large tenant. */
export const MAX_MACHINES = 40;

export interface DashboardData {
  summary: DashboardSummary;
  plants: number;
  /** null when the review queue could not be read (e.g. API key without review access). */
  pendingReview: number | null;
  pendingMore: boolean;
  /** False against the real API: lifecycle per device is not served yet, so EOL/Discontinued read as unknown. */
  lifecycleKnown: boolean;
  /** True when the machine walk hit MAX_MACHINES. */
  truncated: boolean;
  sample: boolean;
}

async function machineRows(m: Machine): Promise<DeviceRow[]> {
  const devices: StoredDevice[] = await listMachineDevices(m.id);
  if (devices.length === 0) return [];
  const coverage: Match[] | null = await machineCoverage(m.id).catch(() => null);
  const spareOf = new Map((coverage ?? []).map((x) => [x.device_name, x]));
  const lifecycle = (catalog: string) => (API_CONFIGURED ? "unknown" as const : demoLifecycle(catalog));

  const items: RiskItemIn[] = devices.map(({ device }) => {
    const match = spareOf.get(device.name);
    const status = lifecycle(device.catalog_number);
    return {
      device,
      criticality: m.criticality ?? 3,
      downtime_cost_per_hour: m.downtime_cost_per_hour,
      lifecycle_status: status === "unknown" ? null : status,
      match: match ? { match_type: match.match_type, qty_available: match.qty_available } : null,
    };
  });
  const risk = await scoreRisk({ items }).catch(() => null);
  const scoreOf = new Map((risk?.scores ?? []).map((s) => [s.device_name, s.score]));

  return devices.map(({ device }) => ({
    name: device.name,
    catalogNumber: device.catalog_number,
    vendor: device.vendor ?? null,
    machineId: m.id,
    machineName: m.name,
    lifecycle: lifecycle(device.catalog_number),
    spare: spareOf.get(device.name)?.match_type ?? null,
    score: scoreOf.get(device.name) ?? null,
  }));
}

export async function loadDashboard(): Promise<DashboardData> {
  const [plants, pending] = await Promise.all([
    listPlants(),
    listPending().catch(() => null),
  ]);
  const lines = (await Promise.all(plants.map((p) => listLines(p.id)))).flat();
  const allMachines = (await Promise.all(lines.map((l) => listMachines(l.id)))).flat();
  const machines = allMachines.slice(0, MAX_MACHINES);
  const rows = (await Promise.all(machines.map(machineRows))).flat();
  return {
    summary: summarize(rows, machines.length),
    plants: plants.length,
    pendingReview: pending ? pending.items.length : null,
    pendingMore: !!pending?.next_cursor,
    lifecycleKnown: !API_CONFIGURED,
    truncated: allMachines.length > MAX_MACHINES,
    sample: !API_CONFIGURED,
  };
}
