/** The area filter's reads (routes/line_areas.py). */
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "@/lib/api/schema";
import { NOTHING, type AreaFilterData } from "./logic";

export type LineAreaNumbers = components["schemas"]["LineAreaNumbersOut"];
export type MyAreaLine = components["schemas"]["MyAreaLine"];
export type ShiftAreaView = components["schemas"]["ShiftAreaOut"];

const enc = encodeURIComponent;
/** The offline demo offers no areas: its sample numbers are the whole line's and could not be filtered honestly. */
async function load(lineId: string): Promise<AreaFilterData> {
  if (!API_CONFIGURED) return NOTHING;
  const d = await api.get<components["schemas"]["AreaFilterOut"]>(`/lines/${enc(lineId)}/area-filter`);
  return { offered: d.offered, total: d.total ?? 0, areas: d.areas ?? [], not_in_area: d.not_in_area ?? [], since: d.since ?? null, my_area: d.my_area ?? null };
}

/** One request for everything on a screen that asks at the same time; the next screen asks again. */
const inFlight = new Map<string, Promise<AreaFilterData>>();
export function getAreaFilter(lineId: string): Promise<AreaFilterData> {
  let p = inFlight.get(lineId);
  if (!p) {
    p = load(lineId).finally(() => setTimeout(() => inFlight.delete(lineId), 2000));
    inFlight.set(lineId, p);
  }
  return p;
}

export async function getMyAreas(): Promise<MyAreaLine[]> {
  if (!API_CONFIGURED) return [];
  return (await api.get<components["schemas"]["MyAreasOut"]>("/me/areas")).lines;
}

export async function setMyArea(lineId: string, areaId: string | null): Promise<MyAreaLine[]> {
  inFlight.delete(lineId);
  await api.put("/me/profile", { body: { my_area: { line_id: lineId, area_id: areaId } } });
  return getMyAreas();
}

export async function getAreaNumbers(lineId: string, days: number): Promise<LineAreaNumbers | null> {
  if (!API_CONFIGURED) return null;
  return api.get<LineAreaNumbers>(`/lines/${enc(lineId)}/area-numbers`, { query: { days } });
}

export async function getShiftArea(reportId: string, area: string): Promise<ShiftAreaView> {
  return api.get<ShiftAreaView>(`/shift-reports/${enc(reportId)}/area`, { query: { area } });
}
