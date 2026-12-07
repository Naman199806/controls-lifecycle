/** Device-page data: where the part is installed and what is on the shelf.
 *  Uses the existing plant/storeroom calls only (mock db when the API is not configured). */
import { API_CONFIGURED, matchSpares } from "@/lib/api";
import { listLines, listMachineDevices, listMachines, listPlants, machineCoverage } from "@/features/plants/api";
import { mockProfile, type DeviceProfile } from "@/features/verdict/lifecycle-facts";
import type { Device, Line, Machine, Match, Plant, StoredDevice, StoreroomItem } from "@/lib/types";

export interface Installation { plant: Plant; line: Line; machine: Machine; stored: StoredDevice }

/** Bounded walk of plant > line > machine (plant scale, same approach as getLine). */
const MAX_MACHINES = 50;

export async function findInstallations(d: Device): Promise<Installation[]> {
  const found: Installation[] = [];
  let seen = 0;
  for (const plant of await listPlants()) {
    for (const line of await listLines(plant.id)) {
      for (const machine of await listMachines(line.id)) {
        if (++seen > MAX_MACHINES) return found;
        for (const stored of await listMachineDevices(machine.id)) {
          if (stored.device.name === d.name && stored.device.catalog_number === d.catalog_number) {
            found.push({ plant, line, machine, stored });
          }
        }
      }
    }
  }
  return found;
}

/** Spare match for this device: the machine's plant storeroom, else the storeroom file loaded this session. */
export async function findSpares(d: Device, installs: Installation[], items: StoreroomItem[]): Promise<Match | null> {
  if (installs.length) {
    const m = (await machineCoverage(installs[0].machine.id)).find((x) => x.catalog_number === d.catalog_number);
    if (m) return m;
  }
  if (items.length) return (await matchSpares([d], items))[0] ?? null;
  return null;
}

/** Lifecycle facts. The v1 API has no per-device lifecycle endpoint yet, so with an API this is empty. */
export async function loadProfile(d: Device): Promise<DeviceProfile> {
  if (API_CONFIGURED) return { description: null, facts: [] };
  return mockProfile(d.catalog_number);
}
