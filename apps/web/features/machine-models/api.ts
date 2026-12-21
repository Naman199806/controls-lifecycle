/** A machine's converted 3D model (brief 314), for the 3D line view (brief 312): GLB bytes by machine id. A machine
 *  without a model, or one whose file cannot be read, is left out, so the view draws its box. Read-only. */
import { API_CONFIGURED, ApiError, api, createClient } from "../../lib/api";
import { lodFor, withModel, type ModelRow } from "./logic";

export interface ModelSource {
  list: () => Promise<ReadonlyArray<ModelRow>>;
  glb: (machineId: string, lod: number) => Promise<ArrayBuffer>;
}

async function glb(machineId: string, lod: number): Promise<ArrayBuffer> {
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
  await client.get(`/machines/${encodeURIComponent(machineId)}/model.glb`, { query: { lod } });
  if (!blob) throw new ApiError("NOT_FOUND", "File not found", 404, null);
  return (blob as Blob).arrayBuffer();
}

const server: ModelSource = { list: async () => (await api.get<{ items: ModelRow[] }>("/machine-models")).items, glb };

export async function getMachineModels(
  machineIds: ReadonlyArray<string>, source: ModelSource | null = API_CONFIGURED ? server : null,
): Promise<Map<string, ArrayBuffer>> {
  const out = new Map<string, ArrayBuffer>();
  if (!source || !machineIds.length) return out;
  const wanted = withModel(await source.list().catch(() => []), machineIds);
  const lod = lodFor(wanted.length);
  // A few at a time: a shop-floor tablet on Wi-Fi.
  for (let i = 0; i < wanted.length; i += 4) {
    await Promise.all(wanted.slice(i, i + 4).map(async ({ machine_id, lods }) => {
      try {
        out.set(machine_id, await source.glb(machine_id, Math.min(lod, lods.length - 1)));
      } catch {
        // Keeps the box.
      }
    }));
  }
  return out;
}
