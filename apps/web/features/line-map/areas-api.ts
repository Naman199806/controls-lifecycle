/** A line's approved areas (brief 340). Offline (no API configured) they are kept in this browser only. These are
 *  Racklore's own records: nothing is written to the plant. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "@/lib/api/schema";
import type { Area } from "./areas";

export type SavedAreas = components["schemas"]["LineAreasOut"];

const path = (lineId: string) => `/lines/${encodeURIComponent(lineId)}/areas`;
const key = (lineId: string) => `line-areas:${lineId}`;
const NONE = (lineId: string): SavedAreas => ({ line_id: lineId, areas: [], approved_by_name: null, approved_at: null });

export async function getAreas(lineId: string): Promise<SavedAreas> {
  if (API_CONFIGURED) return api.get<SavedAreas>(path(lineId));
  try {
    return JSON.parse(localStorage.getItem(key(lineId)) ?? "null") ?? NONE(lineId);
  } catch {
    return NONE(lineId);
  }
}

export async function saveAreas(lineId: string, areas: Area[]): Promise<SavedAreas> {
  if (API_CONFIGURED) return api.put<SavedAreas>(path(lineId), { body: { areas } });
  const saved = { line_id: lineId, areas, approved_by_name: "you (sample)", approved_at: new Date().toISOString() };
  localStorage.setItem(key(lineId), JSON.stringify(saved));
  return saved;
}
