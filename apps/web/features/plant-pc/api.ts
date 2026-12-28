/** GET /plant-pc (brief 367): the signed-in plant's own PCs. Offline nothing is shown on the public status page unless
 *  the sample is asked for with localStorage "racklore.sample.plant-pc" (pictures and browser specs). */
import { API_CONFIGURED, api } from "@/lib/api";
import { sample } from "./mock";
import type { PlantPcList } from "./types";

export async function getPlantPcs(viewing: string): Promise<PlantPcList> {
  if (API_CONFIGURED) return api.get<PlantPcList>("/plant-pc");
  const asked = typeof window !== "undefined" && window.localStorage.getItem("racklore.sample.plant-pc");
  return { tenant_id: viewing, items: asked ? sample().items : [] };
}
