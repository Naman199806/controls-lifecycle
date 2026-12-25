/** Sample data: the offline build's shape choices, kept in memory. The made-up lines of many machines ("sample-7") are
 *  given every shape in turn, so the offline 3D view looks like a line. */
import type { ShapeRow } from "./shape-api";
import { SHAPES, type ShapeChoice } from "./shape";

const CYCLE: ShapeChoice[] = [...SHAPES, "block"];

export function createMockShapes(now: () => number = Date.now) {
  const rows = new Map<string, ShapeRow>();
  const start = (id: string): ShapeRow => {
    const n = Number(/^sample-(\d+)$/.exec(id)?.[1] ?? 0);
    return { machine_id: id, category: "other", shape: n ? CYCLE[(n - 1) % CYCLE.length] : null, set_by_name: null, set_at: null };
  };
  return {
    async list(machineIds: ReadonlyArray<string>): Promise<ShapeRow[]> {
      return machineIds.map((id) => ({ ...(rows.get(id) ?? start(id)) }));
    },
    async set(machineId: string, shape: ShapeChoice | null): Promise<ShapeRow> {
      const row = { ...(rows.get(machineId) ?? start(machineId)), shape, set_by_name: "Sample user", set_at: new Date(now()).toISOString() };
      rows.set(machineId, row);
      return { ...row };
    },
  };
}

export const mockShapes = createMockShapes();
