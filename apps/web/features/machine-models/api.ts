/** A machine's 3D model (brief 314): upload, turn and remove it (brief 318), and its GLB bytes for the 3D line view
 *  (brief 312). A machine without a model, or one whose file cannot be read, is left out, so the view draws its box.
 *  Offline (no API configured) the sample data of ./mock stands in. Nothing here touches a plant system. */
import { API_CONFIGURED, ApiError, api, createClient } from "../../lib/api";
import type { MachineModel } from "./card";
import { lodFor, withModel, type ModelRow } from "./logic";
import { mockModels } from "./mock";

export interface ModelSource {
  list: () => Promise<ReadonlyArray<ModelRow>>;
  glb: (machineId: string, lod: number, version?: string) => Promise<ArrayBuffer>;
}

const enc = encodeURIComponent;

async function glb(machineId: string, lod: number, version?: string): Promise<ArrayBuffer> {
  let blob: Blob | null = null;
  const client = createClient({
    fetch: async (input, init) => {
      const res = await fetch(input, init);
      if (!res.ok) return res;
      blob = await res.blob();
      return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
    },
    timeoutMs: 60_000,
  });
  // `v` only keeps the browser's cache from showing a replaced model.
  await client.get(`/machines/${enc(machineId)}/model.glb`, { query: { lod, v: version } });
  if (!blob) throw new ApiError("NOT_FOUND", "File not found", 404, null);
  return (blob as Blob).arrayBuffer();
}

const list = async () => (await api.get<{ items: MachineModel[] }>("/machine-models")).items;
const server: ModelSource = { list, glb };

export const listModels = (): Promise<MachineModel[]> => (API_CONFIGURED ? list() : mockModels.list());

export async function uploadModel(machineId: string, file: File): Promise<void> {
  if (!API_CONFIGURED) return mockModels.upload(machineId, file.name, await file.slice(0, 200).text());
  const form = new FormData();
  form.append("file", file);
  await api.post(`/machines/${enc(machineId)}/model`, { form, timeoutMs: 120_000 });
}

export async function turnModel(machineId: string, turnDeg: number): Promise<void> {
  if (!API_CONFIGURED) return mockModels.turn(machineId, turnDeg);
  await api.put(`/machines/${enc(machineId)}/model/turn`, { body: { turn_deg: turnDeg } });
}

export async function tipModel(machineId: string, tipX: number, tipZ: number): Promise<void> {
  if (!API_CONFIGURED) return mockModels.tip(machineId, tipX, tipZ);
  await api.put(`/machines/${enc(machineId)}/model/tip`, { body: { tip_x_deg: tipX, tip_z_deg: tipZ } });
}

export async function removeModel(machineId: string): Promise<void> {
  if (!API_CONFIGURED) return mockModels.remove(machineId);
  await api.delete(`/machines/${enc(machineId)}/model`);
}

/** The finest level, for the card's preview. */
export const previewGlb = (model: MachineModel): Promise<ArrayBuffer> =>
  API_CONFIGURED ? glb(model.machine_id, 0, model.built_at ?? undefined) : mockModels.glb();

/** The conversion job's state, or null when it cannot be asked. */
export async function jobState(jobId: string): Promise<string | null> {
  if (!API_CONFIGURED) return null;
  return api.get<{ state: string }>(`/jobs/${enc(jobId)}`).then((j) => j.state, () => null);
}

export interface LineModel { glb: ArrayBuffer; turnDeg: number; tipX: number; tipZ: number }

export async function getMachineModels(
  machineIds: ReadonlyArray<string>, source: ModelSource | null = API_CONFIGURED ? server : null,
): Promise<Map<string, LineModel>> {
  const out = new Map<string, LineModel>();
  if (!source || !machineIds.length) return out;
  const wanted = withModel(await source.list().catch(() => []), machineIds);
  const lod = lodFor(wanted.length);
  // A few at a time: a shop-floor tablet on Wi-Fi.
  for (let i = 0; i < wanted.length; i += 4) {
    await Promise.all(wanted.slice(i, i + 4).map(async ({ machine_id, lods, turn_deg, tip_x_deg, tip_z_deg, built_at }) => {
      try {
        const bytes = await source.glb(machine_id, Math.min(lod, lods.length - 1), built_at ?? undefined);
        out.set(machine_id, { glb: bytes, turnDeg: turn_deg ?? 0, tipX: tip_x_deg ?? 0, tipZ: tip_z_deg ?? 0 });
      } catch {
        // No model for this one: its box stays.
      }
    }));
  }
  return out;
}
