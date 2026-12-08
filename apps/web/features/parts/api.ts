/** Part availability service. Read-only. Offline (no API configured) it runs on the shared mock in ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { createAvailabilityLoader } from "./batcher";
import { mockAvailability } from "./mock";
import type { PartAvailabilityResponse } from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function fetchAvailability(catalogNumbers: string[], plantId: string | null): Promise<PartAvailabilityResponse> {
  if (!API_CONFIGURED) { await pause(150); return mockAvailability(catalogNumbers, plantId); }
  return api.post<PartAvailabilityResponse>("/parts/availability", { body: { catalog_numbers: catalogNumbers, plant_id: plantId } });
}

/** Shared by every PartAvailability on the page: one batched call per screen, cached for a minute. */
export const availability = createAvailabilityLoader(fetchAvailability);
