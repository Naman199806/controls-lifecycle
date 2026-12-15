/** Data quality service (brief 214). Read-only: it reads stored values and decides nothing about parts.
 *  Offline (no API configured) it returns a labelled sample for the demo line and "not monitored" elsewhere. */
import { api, API_CONFIGURED } from "@/lib/api";
import { SAMPLE_LINE_ID } from "@/features/kpi-check/api";
import { sampleDataQuality } from "./sample";
import type { DataQuality } from "./types";

const enc = encodeURIComponent;

export async function getDataQuality(lineId: string, lineName: string, hours = 24): Promise<DataQuality> {
  if (!API_CONFIGURED) {
    if (lineId === SAMPLE_LINE_ID) return sampleDataQuality(lineId, lineName, hours);
    const empty = sampleDataQuality(lineId, lineName, hours);
    const none = { status: "not_enough_data" as const, label: "Not enough data", reasons: ["no live connection is turned on for this line"], gaps: [], minutes_affected: 0 };
    return { ...empty, monitored: false, kpis: { oee: none, availability: none, performance: none, quality: none }, signals: [], problems: [],
      summary: "No live connection is turned on for this line, so there is no data to check yet." };
  }
  return api.get<DataQuality>(`/lines/${enc(lineId)}/data-quality`, { query: { hours } });
}
