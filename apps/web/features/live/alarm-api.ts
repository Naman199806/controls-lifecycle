/** Alarm views for a line. Read-only. Offline (no API configured) it returns the simulation in ./alarm-mock.
 *  With an API it returns null until GET /lines/{id}/alarms is registered (PR integration notes): the panel then
 *  stays hidden instead of requesting a route that does not exist yet. */
import { API_CONFIGURED } from "@/lib/api";
import { simulateAlarms } from "./alarm-mock";
import type { LineAlarms } from "./alarm-types";

export const ALARMS_ROUTE_READY = false;

export async function getLineAlarms(_lineId: string, machineNames: string[]): Promise<LineAlarms | null> {
  if (!API_CONFIGURED) return simulateAlarms(Date.now(), machineNames);
  if (!ALARMS_ROUTE_READY) return null;
  return null;
}
