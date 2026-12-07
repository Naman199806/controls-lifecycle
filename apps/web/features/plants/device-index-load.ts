/** Stored-device index for lists of session devices (installed base): name + catalog -> stored id. */
import { listLines, listMachineDevices, listMachines, listPlants } from "./api";
import { buildDeviceIndex } from "./device-ref";
import type { StoredDevice } from "@/lib/types";

/** Bounded walk of plant > line > machine, same bound as the device page's installation lookup. */
const MAX_MACHINES = 50;

export async function loadDeviceIndex(): Promise<Map<string, string>> {
  const stored: StoredDevice[] = [];
  let seen = 0;
  for (const plant of await listPlants()) {
    for (const line of await listLines(plant.id)) {
      for (const machine of await listMachines(line.id)) {
        if (++seen > MAX_MACHINES) return buildDeviceIndex(stored);
        stored.push(...(await listMachineDevices(machine.id)));
      }
    }
  }
  return buildDeviceIndex(stored);
}
