/** Each machine's own 3D model and the way it faces, by machine id; a machine without one is drawn as a box. With an
 *  API the models come from brief 314's read (`machine-models`); the offline build reads that feature's sample data. */
import { API_CONFIGURED } from "@/lib/api";
import { getMachineModels as readModels, type LineModel } from "../machine-models/api";
import { mockModels } from "../machine-models/mock";

export function getMachineModels(machineIds: ReadonlyArray<string>): Promise<Map<string, LineModel>> {
  return API_CONFIGURED ? readModels(machineIds) : readModels(machineIds, mockModels);
}
