/** The shape choices of a line's machines (brief 338): read for the 3D view and the machine's card, changed from the
 *  card. Offline (no API configured) the sample data of ./shape-mock stands in. Nothing here touches a plant system. */
import type { components } from "../../lib/api/schema";
import { API_CONFIGURED, api } from "../../lib/api";
import { shapeDrawn, type Shape, type ShapeChoice } from "./shape";
import { mockShapes } from "./shape-mock";

export type ShapeRow = components["schemas"]["MachineShapeOut"];

const enc = encodeURIComponent;

/** The rows for the machine's whole line; the offline build answers for the ids it was asked about. */
export async function listShapes(machineIds: ReadonlyArray<string>): Promise<ShapeRow[]> {
  if (!machineIds.length) return [];
  if (!API_CONFIGURED) return mockShapes.list(machineIds);
  return (await api.get<{ items: ShapeRow[] }>(`/machines/${enc(machineIds[0])}/line-shapes`)).items;
}

export async function saveShape(machineId: string, shape: ShapeChoice | null): Promise<ShapeRow> {
  if (!API_CONFIGURED) return mockShapes.set(machineId, shape);
  return api.put<ShapeRow>(`/machines/${enc(machineId)}/shape`, { body: { shape } });
}

/** What to draw for each machine of one line. A read that fails leaves the rule's suggestion from the name. */
export async function getLineShapes(machines: ReadonlyArray<{ id: string; name: string }>): Promise<Map<string, Shape | null>> {
  const rows = await listShapes(machines.map((m) => m.id)).catch(() => []);
  const byId = new Map(rows.map((r) => [r.machine_id, r]));
  return new Map(machines.map(({ id, name }) => {
    const row = byId.get(id);
    return [id, shapeDrawn(name, row?.category ?? null, row?.shape ?? null)];
  }));
}
