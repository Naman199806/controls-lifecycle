/** Loaders for plant/line roll-ups. Same API calls the machine page makes, per machine. */
import { DEMO_LIFECYCLE } from "@/features/risk/lifecycle-source";
import type { Line, Machine, Plant } from "@/lib/types";
import { listLines, listMachineDevices, listMachines, machineCoverage } from "./api";
import { summarizeMachine, summarizePlant, type MachineSummary, type PlantSummary } from "./rollup";

export async function loadMachineSummary(machine: Machine): Promise<MachineSummary> {
  const [devices, matches] = await Promise.all([listMachineDevices(machine.id), machineCoverage(machine.id)]);
  return summarizeMachine(machine, devices, matches, DEMO_LIFECYCLE);
}

export async function loadLineMachines(lineId: string): Promise<MachineSummary[]> {
  return Promise.all((await listMachines(lineId)).map(loadMachineSummary));
}

export interface LineSummary { line: Line; machines: MachineSummary[] }

export async function loadPlantLines(plantId: string): Promise<LineSummary[]> {
  return Promise.all((await listLines(plantId)).map(async (line) => ({ line, machines: await loadLineMachines(line.id) })));
}

export async function loadPlantSummary(plant: Plant): Promise<PlantSummary> {
  const lines = await loadPlantLines(plant.id);
  return summarizePlant(plant, lines.length, lines.flatMap((l) => l.machines));
}
