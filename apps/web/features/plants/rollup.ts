/**
 * Roll-ups for the plant and line screens: per-machine device counts, worst lifecycle status and
 * spare coverage, summed up to lines and plants. The summary is pure; the loaders use the same
 * services the machine page uses (list devices, coverage), one machine at a time.
 */
import type { LifecycleStatus } from "../../components/ui/primitives";
import type { Machine, Match, Plant, StoredDevice } from "../../lib/types";
import { countStatuses, lifecycleOf, STATUS_RANK, worstStatus, type StatusCounts } from "../risk/lifecycle";
import { summarizeCoverage, type CoverageSummary } from "./coverage";
import { assetLifecycle, categoryOf, type AssetLifecycle, type MachineCategory } from "./equipment";

export interface MachineSummary {
  machine: Machine;
  devices: number;
  statuses: StatusCounts;
  worst: LifecycleStatus | null;
  coverage: CoverageSummary;
  category: MachineCategory | null;
  /** The machine's own lifecycle as a whole unit (compressor, robot, CNC...), when it has a model. */
  asset: AssetLifecycle | null;
}

export function summarizeMachine(machine: Machine, devices: StoredDevice[], matches: Match[], demoLifecycle: boolean): MachineSummary {
  const statuses = devices.map((d) => lifecycleOf(d.device.catalog_number, demoLifecycle).status);
  const asset = assetLifecycle(machine, demoLifecycle);
  if (asset) statuses.push(asset.status); // the whole machine counts as one more item at risk
  return {
    machine, devices: devices.length, statuses: countStatuses(statuses), worst: worstStatus(statuses),
    coverage: summarizeCoverage(matches), category: categoryOf(machine), asset,
  };
}

/** Risk first: worst lifecycle status, then criticality, then name. Machines with nothing to rate go last. */
export function byRisk(a: MachineSummary, b: MachineSummary): number {
  const r = (s: MachineSummary) => (s.worst ? STATUS_RANK[s.worst] : -1);
  return r(b) - r(a) || (b.machine.criticality ?? 0) - (a.machine.criticality ?? 0) ||
    a.machine.name.localeCompare(b.machine.name, undefined, { numeric: true });
}

export function addCounts(all: StatusCounts[]): StatusCounts {
  const out = countStatuses([]);
  for (const c of all) for (const k of Object.keys(out) as LifecycleStatus[]) out[k] += c[k];
  return out;
}

export interface MachineLink { id: string; name: string; devices: number; worst: LifecycleStatus | null; category: MachineCategory | null }

export interface PlantSummary {
  plant: Plant; lines: number; machines: number; devices: number; statuses: StatusCounts;
  /** Machines to link from the plants list: worst lifecycle status first, then most devices, then name. */
  machineLinks: MachineLink[];
}

export function machineLinks(machines: MachineSummary[]): MachineLink[] {
  return machines
    .map((m) => ({ id: m.machine.id, name: m.machine.name, devices: m.devices, worst: m.worst, category: m.category }))
    .sort((a, b) =>
      (b.worst ? STATUS_RANK[b.worst] : -1) - (a.worst ? STATUS_RANK[a.worst] : -1) ||
      b.devices - a.devices || a.name.localeCompare(b.name, undefined, { numeric: true }));
}

export function summarizePlant(plant: Plant, lines: number, machines: MachineSummary[]): PlantSummary {
  return {
    plant, lines, machines: machines.length,
    devices: machines.reduce((n, m) => n + m.devices, 0),
    statuses: addCounts(machines.map((m) => m.statuses)),
    machineLinks: machineLinks(machines),
  };
}
