/** Every machine the caller can see, with its line and plant (bounded: 50 plants; machines are read per line). */
import { listLines, listMachines, listPlants } from "../plants/api";
import type { IndexMachine } from "./logic";

export async function loadAllMachines(): Promise<IndexMachine[]> {
  const plants = (await listPlants()).slice(0, 50);
  const perPlant = await Promise.all(plants.map(async (p) => {
    const lines = await listLines(p.id);
    return Promise.all(lines.map(async (l) => (await listMachines(l.id)).map((m) => ({
      id: m.id, name: m.name, lineId: l.id, lineName: l.name, plantName: p.name, criticality: m.criticality,
    }))));
  }));
  return perPlant.flat(2);
}
