/** Each machine's own 3D model as GLB bytes, by machine id; a machine without one is drawn as a box. Brief 314 (model
 *  conversion and storage) is not built yet, so with an API configured there are none: its read goes here. */
import { API_CONFIGURED } from "@/lib/api";
import { sampleModelGlb } from "./sample-model";

export async function getMachineModels(machineIds: ReadonlyArray<string>): Promise<Map<string, ArrayBuffer>> {
  if (API_CONFIGURED) return new Map();
  return new Map(machineIds.filter((id) => id === "mach-filler").map((id) => [id, sampleModelGlb()]));
}
