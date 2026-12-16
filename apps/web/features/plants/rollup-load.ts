/** Loaders for plant/line roll-ups. Same API calls the machine page makes, per machine. */
import { DEMO_LIFECYCLE } from "@/features/risk/lifecycle-source";
import { API_CONFIGURED } from "@/lib/api";
import type { Line, Machine, Plant, StoredDevice } from "@/lib/types";
import { listLines, listMachineDevices, listMachines, listPlantDevices, machineCoverage } from "./api";
import { summarizeMachine, summarizePlant, type MachineSummary, type PlantSummary } from "./rollup";

export async function loadMachineSummary(machine: Machine): Promise<MachineSummary> {
  const [devices, matches] = await Promise.all([listMachineDevices(machine.id), machineCoverage(machine.id)]);
  return summarizeMachine(machine, devices, matches, DEMO_LIFECYCLE);
}

export async function loadLineMachines(lineId: string): Promise<MachineSummary[]> {
  return Promise.all((await listMachines(lineId)).map(loadMachineSummary));
}

export interface LineSummary { line: Line; machines: MachineSummary[] }

/** All the plant's devices in one read, grouped by machine; null = ask machine by machine (demo mode, or an API
 *  without the plant list). Coverage needs no call here: without a storeroom machineCoverage is always empty. */
async function plantDevices(plantId: string): Promise<Map<string, StoredDevice[]> | null> {
  if (!API_CONFIGURED) return null;
  try {
    const byMachine = new Map<string, StoredDevice[]>();
    for (const d of await listPlantDevices(plantId)) {
      const list = byMachine.get(d.machine_id);
      if (list) list.push(d); else byMachine.set(d.machine_id, [d]);
    }
    return byMachine;
  } catch { return null; }
}

export async function loadPlantLines(plantId: string): Promise<LineSummary[]> {
  const [lines, devices] = await Promise.all([listLines(plantId), plantDevices(plantId)]);
  return Promise.all(lines.map(async (line) => ({
    line,
    machines: devices
      ? (await listMachines(line.id)).map((m) => summarizeMachine(m, devices.get(m.id) ?? [], [], DEMO_LIFECYCLE))
      : await loadLineMachines(line.id),
  })));
}

export async function loadPlantSummary(plant: Plant): Promise<PlantSummary> {
  const lines = await loadPlantLines(plant.id);
  return summarizePlant(plant, lines.length, lines.flatMap((l) => l.machines));
}
