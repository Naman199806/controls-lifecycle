/** The plant map's calls (brief 316). Read-only toward plant systems: saving stores a drawing in Racklore only.
 *  Offline (no API configured) everything is sample data. */
import { api, API_CONFIGURED } from "@/lib/api";
import { listLines, listMachines, listPlants } from "../plants/api";
import { sampleMap, samplePreview, sampleSave, sampleStates, type SampleWorld } from "./mock";
import type { LineStateRow, Place, PlanPreview, PlantMap } from "./types";

const base = (plantId: string) => `/plants/${encodeURIComponent(plantId)}/map`;

async function world(plantId: string): Promise<SampleWorld> {
  const [plants, lines] = await Promise.all([listPlants(), listLines(plantId)]);
  const machines = lines.length ? await listMachines(lines[0].id) : [];
  return { plantId, plants, lines, machines };
}

export async function getPlantMap(plantId: string): Promise<PlantMap> {
  if (!API_CONFIGURED) return sampleMap(await world(plantId));
  return api.get<PlantMap>(base(plantId));
}

export async function getLineStates(plantId: string): Promise<LineStateRow[]> {
  if (!API_CONFIGURED) return sampleStates(await listLines(plantId));
  return (await api.get<{ lines: LineStateRow[] }>(`${base(plantId)}/live`)).lines;
}

function form(file: File, units: string, layer: string): FormData {
  const f = new FormData();
  f.set("file", file);
  if (units) f.set("units", units);
  f.set("line_layers", layer);
  return f;
}

export async function previewPlan(plantId: string, file: File, units: string, layer: string): Promise<PlanPreview> {
  if (!API_CONFIGURED) return samplePreview(await world(plantId));
  return api.post<PlanPreview>(`${base(plantId)}/preview`, { form: form(file, units, layer) });
}

export async function savePlan(plantId: string, file: File, units: string, layer: string, places: Place[]): Promise<void> {
  if (!API_CONFIGURED) { sampleSave(plantId, places); return; }
  const body = form(file, units, layer);
  body.set("places", JSON.stringify(places));
  await api.post(`${base(plantId)}/plan`, { form: body });
}
