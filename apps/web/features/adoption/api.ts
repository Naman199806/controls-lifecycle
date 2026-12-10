/** Adoption services (brief 148). Read-only. Offline (no API configured) they run on the mock in ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockAdoption } from "./mock";
import type { AdoptionView, LineAdoption } from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function getLineAdoption(lineId: string, view: AdoptionView = "team", days = 30): Promise<LineAdoption> {
  if (!API_CONFIGURED) { await pause(250); return mockAdoption(lineId, view, days); }
  return api.get<LineAdoption>(`/lines/${encodeURIComponent(lineId)}/adoption`, { query: { view, days } });
}
