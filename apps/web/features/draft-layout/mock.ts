/** Sample data for the offline build: the machines in their list order, drawn in one simple row. Signed in, the
 *  server's rule decides the order, the rows and the sizes. */
import { addBelt } from "../layout-editor/belts";
import { emptyDrawing, placeMachine } from "../layout-editor/logic";
import { listMachines } from "../plants/api";
import { mockLayouts } from "../layout-editor/mock";
import type { Entry, Status } from "./logic";

interface Kept { order: Entry[]; confirmed_at: string | null; replaced: boolean }
const key = (lineId: string) => `cl.mock-draft.${lineId}`;

function read(lineId: string): Kept | null {
  try { return JSON.parse(window.sessionStorage.getItem(key(lineId)) ?? "null") as Kept | null; } catch { return null; }
}
function write(lineId: string, kept: Kept) {
  try { window.sessionStorage.setItem(key(lineId), JSON.stringify(kept)); } catch {}
}

export const mockDrafts = {
  async status(lineId: string): Promise<Status> {
    const machines = await listMachines(lineId);
    const kept = read(lineId);
    const draft = !!kept && !kept.confirmed_at && !kept.replaced;
    return {
      line_id: lineId, made: !!kept, has_drawing: !!kept, can_draft: !kept || draft, published_not_to_scale: draft, newest_not_to_scale: draft,
      made_by_name: kept ? "Sample person" : null, made_at: null, confirmed_by_name: kept?.confirmed_at ? "Sample person" : null,
      confirmed_at: kept?.confirmed_at ?? null, basis: kept ? "approved" : "list",
      why: kept ? "The order used for the draft." : "Sample data: the order of the machine list. Drag them into the order product flows.",
      order: kept?.order ?? machines.map((m) => ({ machine_id: m.id, place: "next" as const })),
      machines: machines.map((m) => ({ machine_id: m.id, name: m.name, shape: "block", width_mm: 2000, depth_mm: 1500, height_mm: 1500, source: "Sample size, not measured" })),
    };
  },
  async make(lineId: string, order: Entry[]): Promise<number> {
    const machines = new Map((await listMachines(lineId)).map((m) => [m.id, m]));
    let n = 0;
    const id = () => `3430000${lineId.length % 10}-0000-4000-8000-${String(++n).padStart(12, "0")}`;
    let d = { ...emptyDrawing(Math.max(30_000, order.length * 4000 + 4000)), note: "Draft: not to scale (sample data)" };
    for (const [i, e] of order.entries()) {
      const machine = machines.get(e.machine_id);
      if (machine) d = placeMachine(d, id(), machine, [2000 + i * 4000, 4500]);
    }
    for (const [i, item] of d.items.slice(1).entries()) d = addBelt(d, d.items[i].id, item.id, id);
    const version = mockLayouts.save(lineId, d).layout.version;
    write(lineId, { order, confirmed_at: null, replaced: false });
    return version;
  },
  confirm(lineId: string) {
    const kept = read(lineId);
    if (kept) write(lineId, { ...kept, confirmed_at: new Date().toISOString() });
  },
  replaced(lineId: string) {
    const kept = read(lineId);
    if (kept) write(lineId, { ...kept, replaced: true });
  },
};
