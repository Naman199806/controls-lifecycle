/**
 * Reads the dashboard from the existing plant, coverage, risk and review services (read-only).
 * Offline they run on their own mock modules, so this file has no mock branch except lifecycle.
 *
 * Whole machines (compressors, robots, CNC...) carry their own saved score (GET /machines/{id}/risk,
 * brief 70); they join the parts in "Top risks", each row labelled. With the API, a machine's saved
 * device lifecycle is used when it has been refreshed, so End of Life / Discontinued are real counts.
 */
import { API_CONFIGURED, scoreRisk } from "@/lib/api";
import { listLines, listMachineDevices, listMachines, listPlants, machineCoverage } from "@/features/plants/api";
import { listPending } from "@/features/review/api";
import { getOwnRisk, type OwnRisk } from "@/features/risk/machine-risk-api";
import { ownLifecycle } from "@/features/risk/machine-risk";
import { toLifecycleStatus, type LifecycleStatus } from "../ui/lifecycle";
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
  /** False against the real API until a machine's risk was refreshed (saved lifecycle per device and machine). */
  lifecycleKnown: boolean;
  /** True when the machine walk hit MAX_MACHINES. */
  truncated: boolean;
  sample: boolean;
}

interface MachineRows { parts: DeviceRow[]; own: DeviceRow | null; saved: boolean }

/** The machine's own row, from its saved (or offline sample) whole-machine score. */
export function ownRow(m: Machine, risk: OwnRisk | null): DeviceRow | null {
  const eq = risk?.equipment;
  if (!eq) return null;
  return {
    kind: "machine", name: m.name, catalogNumber: eq.model ?? "", vendor: eq.oem ?? null, machineId: m.id,
    machineName: m.name, lifecycle: ownLifecycle(eq), spare: null, score: eq.score, category: eq.category,
  };
}

async function machineRows(m: Machine): Promise<MachineRows> {
  const [devices, ownRisk] = await Promise.all([
    listMachineDevices(m.id),
    getOwnRisk(m).catch(() => null),
  ]);
  const own = ownRow(m, ownRisk);
  const saved = !!ownRisk?.computedAt;
  if (devices.length === 0) return { parts: [], own, saved };
  const coverage: Match[] | null = await machineCoverage(m.id).catch(() => null);
  const spareOf = new Map((coverage ?? []).map((x) => [x.device_name, x]));
  const savedOf = new Map((ownRisk?.saved?.scores ?? []).map((x) => [x.device_id, x]));
  const lifecycle = (d: StoredDevice): LifecycleStatus => {
    if (!API_CONFIGURED) return demoLifecycle(d.device.catalog_number);
    return toLifecycleStatus(savedOf.get(d.id)?.lifecycle_status);
  };

  const items: RiskItemIn[] = devices.map((d) => {
    const { device } = d;
    const match = spareOf.get(device.name);
    const status = lifecycle(d);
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

  const parts = devices.map((d) => ({
    kind: "part" as const,
    name: d.device.name,
    catalogNumber: d.device.catalog_number,
    vendor: d.device.vendor ?? null,
    machineId: m.id,
    machineName: m.name,
    lifecycle: lifecycle(d),
    spare: spareOf.get(d.device.name)?.match_type ?? null,
    score: scoreOf.get(d.device.name) ?? null,
  }));
  return { parts, own, saved };
}

export async function loadDashboard(): Promise<DashboardData> {
  const [plants, pending] = await Promise.all([
    listPlants(),
    listPending().catch(() => null),
  ]);
  const lines = (await Promise.all(plants.map((p) => listLines(p.id)))).flat();
  const allMachines = (await Promise.all(lines.map((l) => listMachines(l.id)))).flat();
  const machines = allMachines.slice(0, MAX_MACHINES);
  const perMachine = await Promise.all(machines.map(machineRows));
  const parts = perMachine.flatMap((x) => x.parts);
  const own = perMachine.map((x) => x.own).filter((x): x is DeviceRow => x != null);
  return {
    summary: summarize(parts, allMachines.length, undefined, own),
    plants: plants.length,
    pendingReview: pending ? pending.items.length : null,
    pendingMore: !!pending?.next_cursor,
    lifecycleKnown: !API_CONFIGURED || perMachine.some((x) => x.saved),
    truncated: allMachines.length > MAX_MACHINES,
    sample: !API_CONFIGURED,
  };
}
