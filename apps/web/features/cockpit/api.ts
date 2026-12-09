/** Cockpit services (brief 123). Read-only toward plant systems. Offline (no API configured) they run on ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockCockpit, mockDigest } from "./mock";
import type { Cockpit, CockpitDigest } from "./types";

const enc = encodeURIComponent;
const pause = (ms = 150) => new Promise((r) => setTimeout(r, ms));

export async function getCockpit(lineId: string): Promise<Cockpit> {
  if (!API_CONFIGURED) { await pause(); return mockCockpit(lineId); }
  return api.get<Cockpit>(`/lines/${enc(lineId)}/cockpit`);
}

export async function getCockpitDigest(lineId: string): Promise<CockpitDigest> {
  if (!API_CONFIGURED) { await pause(); return mockDigest(lineId); }
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  return api.get<CockpitDigest>(`/lines/${enc(lineId)}/cockpit/digest`, { query: { base_url: origin || undefined } });
}
