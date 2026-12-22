/** Sample data: the offline build's machine models, kept in memory. The filler starts with an invented model; an upload
 *  "converts" for a moment, and a file that does not look like STEP or IGES fails, as on the server. */
import { sampleModelGlb } from "../line-3d/sample-model";
import type { MachineModel } from "./card";

export const CONVERT_MS = 2500;

export function createMockModels(now: () => number = Date.now, glb: () => ArrayBuffer = sampleModelGlb) {
  const lods = () => [{ lod: 0, bytes: glb().byteLength, triangles: 36 }];
  const rows = new Map<string, MachineModel & { done?: number; readable?: boolean }>([["mach-filler", {
    machine_id: "mach-filler", file_name: "SAMPLE_filler.step", state: "ready", lods: lods(), size_mm: [3500, 2600, 3000],
    turn_deg: 0, built_at: "2026-12-01T00:00:00Z",
  }]]);
  const get = (id: string) => {
    const row = rows.get(id);
    if (!row) throw new Error("This machine has no 3D model");
    return row;
  };
  return {
    async list(): Promise<MachineModel[]> {
      for (const [id, row] of rows) {
        if (row.state !== "queued" || now() < row.done!) continue;
        rows.set(id, row.readable
          ? { ...row, state: "ready", lods: lods(), size_mm: [3500, 2600, 3000], built_at: new Date(now()).toISOString() }
          : { ...row, state: "failed", error: "The file could not be read as STEP or IGES. Export it again and upload that." });
      }
      return [...rows.values()].map((r) => ({ ...r }));
    },
    /** `head` is the file's first few bytes, as text. */
    async upload(machineId: string, fileName: string, head: string): Promise<void> {
      const old = rows.get(machineId);
      rows.set(machineId, {
        machine_id: machineId, file_name: fileName, state: "queued", error: null, lods: old?.lods ?? [], size_mm: old?.size_mm,
        turn_deg: old?.turn_deg ?? 0, tip_x_deg: old?.tip_x_deg, tip_z_deg: old?.tip_z_deg, built_at: old?.built_at, done: now() + CONVERT_MS,
        readable: /^\s*ISO-10303-21;/.test(head) || head.split("\n")[0].charAt(72) === "S",
      });
    },
    async turn(machineId: string, turnDeg: number): Promise<void> { get(machineId).turn_deg = turnDeg; },
    async tip(machineId: string, tipX: number, tipZ: number): Promise<void> { Object.assign(get(machineId), { tip_x_deg: tipX, tip_z_deg: tipZ }); },
    async remove(machineId: string): Promise<void> { get(machineId); rows.delete(machineId); },
    async glb(): Promise<ArrayBuffer> { return glb(); },
  };
}

/** The one the offline build's card, list and 3D view share. */
export const mockModels = createMockModels();
