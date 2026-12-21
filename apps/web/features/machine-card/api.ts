/** One call for the card, a second for its slow sections. Offline (no API configured) the same calls use ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { getMachine } from "@/features/plants/api";
import { dayStart } from "./logic";
import { sampleSummary } from "./mock";
import type { MachineSummary } from "./types";

export async function getSummary(machineId: string, part: "first" | "later"): Promise<MachineSummary> {
  if (!API_CONFIGURED) return sampleSummary(machineId, (await getMachine(machineId)).name, part);
  return api.get<MachineSummary>(`/machines/${encodeURIComponent(machineId)}/summary`, {
    query: { for: "card", part, day_start: dayStart(new Date()) },
  });
}
