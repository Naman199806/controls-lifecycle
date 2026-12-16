/** Hub client (brief 234). Read-only toward plant systems; offline it runs on ./mock. */
import { API_CONFIGURED, api } from "../../lib/api";
import { mockHub } from "./mock";
import type { Hub, Queue } from "./types";

const pause = () => new Promise((r) => setTimeout(r, 100));

export async function getHub(plantId?: string): Promise<Hub> {
  if (!API_CONFIGURED) { await pause(); return mockHub(plantId); }
  return api.get<Hub>("/plant-hub", { query: { plant_id: plantId } });
}

/** A department's queue in one plant over the last 4 weeks (227). Null when it cannot be read: "no data yet". */
export async function getQueue(departmentKey: string, plantId: string): Promise<Queue | null> {
  if (!API_CONFIGURED) return null;
  try {
    return await api.get<Queue>(`/departments/${encodeURIComponent(departmentKey)}/work-counts`, { query: { plant_id: plantId } });
  } catch {
    return null;
  }
}
