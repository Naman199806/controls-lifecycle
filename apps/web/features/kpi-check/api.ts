/** KPI check service (brief 161). Read-only: it reads what was imported, nothing goes back to the MES.
 *  Offline (no API configured) it returns the synthetic sample for the demo line, and an empty check elsewhere. */
import { api, API_CONFIGURED } from "@/lib/api";
import { sampleKpiCheck } from "./sample";
import type { KpiCheck } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
export const SAMPLE_LINE_ID = "line-a1";

export async function getKpiCheck(lineId: string, lineName: string, range: { from?: string; to?: string } = {}): Promise<KpiCheck> {
  if (!API_CONFIGURED) {
    await pause(150);
    if (lineId === SAMPLE_LINE_ID) return sampleKpiCheck(lineId, lineName);
    const empty = sampleKpiCheck(lineId, lineName, false);
    return { ...empty, shifts: [], tiles: empty.tiles.map((t) => ({ ...t, compared: 0, within: 0, share_within: null, max_abs_difference_points: null })),
      notes: ["No production counts for this line in this range: import the plant's per-shift counts first."], data: { runs: 0, events: 0 } };
  }
  const query: Record<string, string> = {};
  if (range.from) query.from = range.from;
  if (range.to) query.to = range.to;
  return api.get<KpiCheck>(`/lines/${enc(lineId)}/kpi-check`, { query });
}
