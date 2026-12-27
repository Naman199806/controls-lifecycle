/** Saved views and part places (brief 342): services/api routes/line_3d.py. Offline build (no API configured): kept in
 *  this browser only, labelled as sample on the page. Read-only toward plant systems. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
export type SavedView = S["SavedViewOut"];
export type SavedViewBody = S["SavedViewIn"];
export type PartPlace = S["PartPlaceOut"];
export type PartPlaces = S["PartPlacesOut"];
export type PartPlaceBody = S["PartPlaceIn"];

const line = (id: string) => `/lines/${encodeURIComponent(id)}`;
const machine = (id: string) => `/machines/${encodeURIComponent(id)}/part-places`;

function kept<T>(key: string): T[] {
  try { return JSON.parse(window.localStorage.getItem(`racklore.line3d.${key}`) ?? "[]") as T[]; } catch { return []; }
}
function keep<T>(key: string, list: T[]): T[] {
  try { window.localStorage.setItem(`racklore.line3d.${key}`, JSON.stringify(list)); } catch { /* storage is off */ }
  return list;
}

export async function getViews(lineId: string): Promise<SavedView[]> {
  if (!API_CONFIGURED) return kept<SavedView>(`views.${lineId}`);
  return (await api.get<S["SavedViewsOut"]>(`${line(lineId)}/views`)).views;
}

export async function saveView(lineId: string, scope: SavedView["scope"], body: SavedViewBody): Promise<void> {
  if (!API_CONFIGURED) {
    const others = kept<SavedView>(`views.${lineId}`).filter((v) => v.scope !== scope || v.name !== body.name);
    keep(`views.${lineId}`, [...others, { ...body, id: crypto.randomUUID(), scope, mine: scope === "mine", by: body.your_name ?? "" }]);
    return;
  }
  await api.post(`${line(lineId)}/${scope === "line" ? "named-views" : "views"}`, { body });
}

export async function removeView(lineId: string, view: Pick<SavedView, "id" | "scope">): Promise<void> {
  if (!API_CONFIGURED) { keep(`views.${lineId}`, kept<SavedView>(`views.${lineId}`).filter((v) => v.id !== view.id)); return; }
  await api.delete(`${line(lineId)}/${view.scope === "line" ? "named-views" : "views"}/${encodeURIComponent(view.id)}`);
}

export async function getPlaces(machineId: string): Promise<PartPlaces> {
  if (!API_CONFIGURED) return { places: kept<PartPlace>(`places.${machineId}`), can_place: true };
  return api.get<PartPlaces>(machine(machineId));
}

export async function placePart(machineId: string, body: PartPlaceBody): Promise<PartPlaces> {
  if (!API_CONFIGURED) {
    const { your_name, ...at } = body;
    const others = kept<PartPlace>(`places.${machineId}`).filter((p) => p.catalog_number !== body.catalog_number);
    return { places: keep(`places.${machineId}`, [...others, { ...at, placed_by: your_name, placed_at: new Date().toISOString() }]), can_place: true };
  }
  return api.put<PartPlaces>(machine(machineId), { body });
}

export async function removePart(machineId: string, catalogNumber: string): Promise<PartPlaces> {
  if (!API_CONFIGURED) {
    return { places: keep(`places.${machineId}`, kept<PartPlace>(`places.${machineId}`).filter((p) => p.catalog_number !== catalogNumber)), can_place: true };
  }
  return api.delete<PartPlaces>(machine(machineId), { query: { catalog_number: catalogNumber } });
}
