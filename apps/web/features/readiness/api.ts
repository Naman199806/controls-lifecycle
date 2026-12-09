/** Line readiness service (brief 126). Read-only. Offline (no API configured) it runs on the sample in ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockReadiness } from "./mock";
import type { Readiness } from "./types";

export async function getReadiness(lineId: string): Promise<Readiness> {
  if (!API_CONFIGURED) { await new Promise((r) => setTimeout(r, 150)); return mockReadiness(lineId); }
  return api.get<Readiness>(`/lines/${encodeURIComponent(lineId)}/readiness`);
}
