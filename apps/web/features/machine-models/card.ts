/** What the "3D model" card and the line's model list say (brief 318). Pure. */

/** The server's limit (`cad.MAX_MODEL_BYTES`): checked here too, so a huge file is not sent first. */
export const MAX_MODEL_BYTES = 25 * 1024 * 1024;
export const MODEL_ACCEPT = ".step,.stp,.iges,.igs";
export const STOPPED_REASON = "The conversion stopped before it finished. Upload the file again.";

export interface MachineModel {
  machine_id: string;
  file_name: string;
  state: "queued" | "ready" | "failed";
  error?: string | null;
  job_id?: string | null;
  lods: ReadonlyArray<{ lod: number; bytes: number; triangles: number }>;
  size_mm?: number[] | null;
  turn_deg: number;
  tip_x_deg?: number;
  tip_z_deg?: number;
  built_at?: string | null;
}

export function fileProblem({ name, size }: { name: string; size: number }): string | null {
  if (!/\.(step|stp|iges|igs)$/i.test(name)) return "Choose a STEP (.step, .stp) or IGES (.igs, .iges) file.";
  if (!size) return "That file is empty.";
  if (size > MAX_MODEL_BYTES) return `The model is over ${MAX_MODEL_BYTES / 1024 / 1024} MB. Export a simplified model (outer shell, no fasteners) and upload that.`;
  return null;
}

export interface CardState {
  state: "none" | "converting" | "ready" | "failed";
  /** There is a converted model to show: a newer upload keeps the earlier one until its own is ready. */
  preview: boolean;
  reason: string | null;
}

export function cardState(model: MachineModel | null, jobState?: string | null): CardState {
  if (!model) return { state: "none", preview: false, reason: null };
  const preview = model.lods.length > 0;
  if (model.state === "failed") return { state: "failed", preview, reason: model.error ?? STOPPED_REASON };
  // A job can die without recording why (the worker was stopped): say so instead of "converting" for ever.
  if (model.state === "queued") return jobState === "failed" ? { state: "failed", preview, reason: STOPPED_REASON } : { state: "converting", preview, reason: null };
  return { state: "ready", preview, reason: null };
}

/** One quarter turn: 1 is clockwise seen from above, -1 the other way. */
export const nextTurn = (deg: number, way: 1 | -1) => (((deg + way * 90) % 360) + 360) % 360;

/** `size_mm` is width, height, depth as the model file has it. A tip (about z first, then x, as it is drawn) changes
 *  which of them stands up; a turn is not counted. */
export function sizeText(size: ReadonlyArray<number> | null | undefined, tipX = 0, tipZ = 0): string | null {
  if (!size || size.length < 3) return null;
  let [w, h, d] = size.map((v) => (v / 1000).toFixed(1));
  if (tipZ % 180) [w, h] = [h, w];
  if (tipX % 180) [h, d] = [d, h];
  return `${w} m wide, ${d} m deep, ${h} m high`;
}

export interface LineRow { id: string; name: string; drawn: "model" | "box"; note: "converting" | "failed" | null }

export function lineRows(machines: ReadonlyArray<{ id: string; name: string }>, models: ReadonlyArray<MachineModel>): LineRow[] {
  const byId = new Map(models.map((m) => [m.machine_id, m]));
  return machines.map(({ id, name }) => {
    const model = byId.get(id) ?? null;
    const { state, preview } = cardState(model);
    return { id, name, drawn: preview ? "model" : "box", note: state === "converting" || state === "failed" ? state : null };
  });
}
