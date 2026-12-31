/** Line KPI services. Read-only toward the MES: we import its exports, never write back.
 *  Offline (no API configured) they return the generated demo line (./demo-data) or an empty report. */
import { api, API_CONFIGURED } from "@/lib/api";
import { sampleNotRead } from "../parts-read/sample";
import { DEMO_LINE_ID, DEMO_LINE_KPIS, DEMO_SUMMARY } from "./demo-data";
import { emptyLineKpis } from "./logic";
import type { KpiImport, KpiSummary, LineKpis, MesKind } from "./types";

import { addReading } from "@/features/reading/form";
import type { Switched } from "@/features/reading/notes";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));

export async function getLineKpis(lineId: string, lineName: string, days = 7): Promise<LineKpis> {
  if (!API_CONFIGURED) {
    await pause(200);
    if (lineId === DEMO_LINE_ID) {
      const missed = sampleNotRead("2026-12-06");                     // brief 383: parts made while not read
      const [shift, ...shifts] = DEMO_LINE_KPIS.by_shift;
      const k = { ...DEMO_LINE_KPIS, line: { id: lineId, name: lineName },
        current: { ...DEMO_LINE_KPIS.current, parts_not_read: missed },
        by_shift: [{ ...shift, parts_not_read: missed }, ...shifts] };
      // Brief 144: a one-day window is the demo week's last day ("OEE today"), as the API returns, not the whole week.
      return days === 1 ? { ...k, current: k.trend[k.trend.length - 1] } : k;
    }
    return emptyLineKpis(lineId, lineName, DEMO_LINE_KPIS.window.end, days);
  }
  return api.get<LineKpis>(`/lines/${enc(lineId)}/kpis`, { query: { days } });
}

export async function getKpiSummary(days = 7): Promise<KpiSummary> {
  if (!API_CONFIGURED) { await pause(200); return DEMO_SUMMARY; }
  return api.get<KpiSummary>("/kpis/summary", { query: { days } });
}

export async function importMesExport(file: File, kind: MesKind | "auto" = "auto", pick?: Switched): Promise<KpiImport> {
  if (!API_CONFIGURED) {
    await pause(400);
    return {
      id: "mock-import", filename: file.name, kind: kind === "production" ? "production" : "downtime",
      file_type: file.name.toLowerCase().endsWith(".xlsx") ? "xlsx" : "csv", total_rows: 0, imported_rows: 0,
      rejected_rows: 0, matched_rows: 0, unmatched_rows: 0, rejected: [], unmatched: [],
    };
  }
  const form = new FormData();
  form.append("file", file);
  form.append("kind", kind);
  return api.post<KpiImport>("/kpis/import", { form: addReading(form, pick) });
}
