/** GET /lines/{id}/catch-up. Offline (no API configured) nothing is catching up, unless the sample is asked for with
 *  localStorage "racklore.sample.catch-up" (pictures and browser specs). */
import { API_CONFIGURED, api } from "@/lib/api";
import type { CatchUp } from "./logic";

const NONE: CatchUp = { catching_up: false, values_up_to: null, seconds_left: null };

export async function getCatchUp(lineId: string): Promise<CatchUp> {
  if (!API_CONFIGURED) {
    const sample = typeof window === "undefined" ? null : window.localStorage.getItem("racklore.sample.catch-up");
    return sample ? { ...NONE, ...(JSON.parse(sample) as Partial<CatchUp>) } : NONE;
  }
  return api.get<CatchUp>(`/lines/${encodeURIComponent(lineId)}/catch-up`);
}
