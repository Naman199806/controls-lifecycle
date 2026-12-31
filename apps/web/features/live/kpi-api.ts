/** Live KPI numbers (brief 284). Reads only: GET /lines/{id}/live-kpis. The one write is the owner's thresholds for the
 *  card (PUT /lines/{id}/live-thresholds), which is Racklore's own setting, never a plant system. Offline it serves ./kpi-mock
 *  and keeps thresholds in this browser. */
import { listMachines } from "@/features/plants/api";
import { api, API_CONFIGURED } from "@/lib/api";
import { liveKpisMock } from "./kpi-mock";
import type { LiveKpis, Thresholds } from "./kpi-types";

const enc = encodeURIComponent;
const LS = (id: string) => `live-thresholds:${id}`;

function localThresholds(lineId: string): Thresholds | null {
  try { const raw = typeof localStorage === "undefined" ? null : localStorage.getItem(LS(lineId)); return raw ? JSON.parse(raw) as Thresholds : null; }
  catch { return null; }
}

export async function getLiveKpis(lineId: string, lineName: string): Promise<LiveKpis> {
  if (!API_CONFIGURED) {
    const machines = await listMachines(lineId).catch(() => []);
    const k = liveKpisMock(lineId, lineName, Date.now(), machines);
    const t = localThresholds(lineId);
    return t ? { ...k, thresholds: t } : k;
  }
  return api.get<LiveKpis>(`/lines/${enc(lineId)}/live-kpis`);
}

export async function saveThresholds(lineId: string, t: Thresholds): Promise<Thresholds> {
  if (!API_CONFIGURED) { localStorage.setItem(LS(lineId), JSON.stringify(t)); return t; }
  return api.put<Thresholds>(`/lines/${enc(lineId)}/live-thresholds`, { body: t });
}
