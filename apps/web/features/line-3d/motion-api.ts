/** The read the belts move by (brief 341): GET /lines/{id}/motion, read-only. The offline build answers with sample
 *  readings, which the page labels as sample data. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "@/lib/api/schema";
import type { Replay } from "../map-overlays/types";
import { sampleMotion } from "./motion-mock";

export type Motion = components["schemas"]["MotionOut"];
type Machines = ReadonlyArray<{ id: string; name: string }>;

/** With a replay: the readings of its shift. Without: the last minutes. */
export async function getMotion(lineId: string, replay: Replay | null, mockMachines: Machines): Promise<Motion> {
  if (!API_CONFIGURED) return sampleMotion(lineId, mockMachines, replay);
  const shift = replay?.shift;
  const query = shift ? { start: shift.start, end: new Date(Math.min(Date.parse(shift.end), Date.parse(replay.as_of))).toISOString() } : {};
  return api.get<Motion>(`/lines/${encodeURIComponent(lineId)}/motion`, { query });
}
