/** Brief 352's routes. Offline (no API configured) invented sizes stand in, one of each source, labelled as sample. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "../../lib/api/schema";
import type { MachineRef } from "./logic";
import type { MachineSize } from "./sizes";

export type MachineSizes = components["schemas"]["MachineSizesOut"];

const path = (lineId: string) => `/lines/${encodeURIComponent(lineId)}/machine-sizes`;

const SAMPLE: [MachineSize["source"], number, number, number | null][] = [
  ["model", 3200, 2200, null], ["data_sheet", 2600, 1400, 800], ["guess", 2000, 1500, null], ["same_model", 1800, 1800, null],
];

export function sampleSizes(machines: readonly MachineRef[]): MachineSizes {
  return {
    unread_data_sheets: 0,
    machines: machines.map((m, n) => {
      const [source, width_mm, depth_mm, clear_mm] = SAMPLE[n % SAMPLE.length];
      return { machine_id: m.id, name: m.name, model: "", shape: "block", width_mm, depth_mm, height_mm: 2000, source, note: "Sample size (invented)", clear_mm };
    }),
  };
}

export async function listSizes(lineId: string, machines: readonly MachineRef[]): Promise<MachineSizes> {
  if (!API_CONFIGURED) return sampleSizes(machines);
  return api.get<MachineSizes>(path(lineId));
}

export const readDataSheets = (lineId: string) => api.post<MachineSizes>(`${path(lineId)}/read-data-sheets`);
