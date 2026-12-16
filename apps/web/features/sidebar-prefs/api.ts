/**
 * Your sidebar (brief 221): GET/PUT/DELETE /me/sidebar and GET/PUT /plants/{id}/sidebar. Without an API (demo) or
 * when it cannot answer, the same things live in this browser only, and the panel labels them as a sample.
 */
import { api, API_CONFIGURED } from "@/lib/api";
import { getActiveTenantId } from "@/lib/api/client";
import type { components } from "../../lib/api/schema";
import type { Prefs } from "./logic";

type S = components["schemas"];
export type PlantSidebar = S["PlantSidebarOut"];
export type PlantSidebarIn = S["PlantSidebarIn"];
export interface MySidebar extends PlantSidebar { prefs: Prefs | null; sample: boolean }

const enc = encodeURIComponent;
export const PREFS_KEY = "rl.sidebar.v1";
export const PLANT_KEY = "rl.sidebar-plant.v1";

const mineKey = (userId: string | null) => `${PREFS_KEY}:${getActiveTenantId() ?? "-"}:${userId ?? "-"}`;
const plantKey = (plantId: string) => `${PLANT_KEY}:${plantId}`;

function read<T>(key: string): T | null {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw || raw.length > 20000) return null;
    const v: unknown = JSON.parse(raw);
    return v && typeof v === "object" ? (v as T) : null;
  } catch { return null; }
}

function write(key: string, v: unknown): void {
  try {
    if (v == null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, JSON.stringify(v));
  } catch { /* blocked storage: the choice lasts until reload */ }
}

/** Whatever was stored, as prefs (junk is ignored). */
export function parsePrefs(v: unknown): Prefs | null {
  const p = v as Partial<Prefs> | null;
  if (!p || !Array.isArray(p.pins)) return null;
  const pins = p.pins.filter((x) => x && typeof x.key === "string").map((x) => ({
    key: x.key,
    ...(typeof x.label === "string" ? { label: x.label } : {}),
    ...(typeof x.group === "string" ? { group: x.group } : {}),
  }));
  return { pins, groups: Array.isArray(p.groups) ? p.groups.filter((g) => typeof g === "string") : [] };
}

const EMPTY: PlantSidebar = { plant_id: null, defaults: {}, locked: [] };

function local(userId: string | null, plantId: string | null): MySidebar {
  const plant = plantId ? read<PlantSidebar>(plantKey(plantId)) : null;
  return { ...EMPTY, ...plant, plant_id: plantId, prefs: parsePrefs(read(mineKey(userId))), sample: true };
}

export async function getSidebar(userId: string | null, demoPlant: () => Promise<string | null>): Promise<MySidebar> {
  if (!API_CONFIGURED) return local(userId, await demoPlant().catch(() => null));
  try {
    const got = await api.get<S["MySidebarOut"]>("/me/sidebar");
    return { ...got, prefs: parsePrefs(got.prefs), sample: false };
  } catch {
    return local(userId, null);
  }
}

export async function saveSidebar(userId: string | null, prefs: Prefs | null, sample: boolean): Promise<void> {
  if (sample) { write(mineKey(userId), prefs); return; }
  if (prefs) await api.put("/me/sidebar", { body: prefs });
  else await api.delete("/me/sidebar");
}

export async function getPlantSidebar(plantId: string): Promise<PlantSidebar> {
  if (!API_CONFIGURED) return { ...EMPTY, ...read<PlantSidebar>(plantKey(plantId)), plant_id: plantId };
  return api.get<PlantSidebar>(`/plants/${enc(plantId)}/sidebar`);
}

export async function savePlantSidebar(plantId: string, body: PlantSidebarIn): Promise<PlantSidebar> {
  if (!API_CONFIGURED) {
    const out = { plant_id: plantId, defaults: body.defaults ?? {}, locked: body.locked ?? [] };
    write(plantKey(plantId), out);
    return out;
  }
  return api.put<PlantSidebar>(`/plants/${enc(plantId)}/sidebar`, { body });
}
