/** Each machine's own 3D model as GLB bytes, by machine id; a machine without one is drawn as a box. With an API the
 *  models come from brief 314's read (`machine-models`); the offline build draws one made-up sample model. */
import { API_CONFIGURED } from "@/lib/api";
import { getMachineModels as readModels } from "../machine-models/api";
import { sampleModelGlb } from "./sample-model";

export async function getMachineModels(machineIds: ReadonlyArray<string>): Promise<Map<string, ArrayBuffer>> {
  if (API_CONFIGURED) return readModels(machineIds);
  return new Map(machineIds.filter((id) => id === "mach-filler").map((id) => [id, sampleModelGlb()]));
}
