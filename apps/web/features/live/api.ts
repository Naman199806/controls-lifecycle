/** Live line status. Read-only: the collectors subscribe to PLC / MQTT data; nothing is written back.
 *  Offline (no API configured) it returns the simulated line in ./mock, advancing with the clock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { localDayStart } from "./logic";
import { simulateLine } from "./mock";
import type { LineLive } from "./types";

const enc = encodeURIComponent;

/** `mockMachines`: in mock mode, the line's machines to animate (the simulated line when omitted or empty). */
export async function getLineLive(lineId: string, lineName: string, params = 4,
  mockMachines?: Array<{ id: string; name: string }>): Promise<LineLive> {
  const dayStart = localDayStart();
  if (!API_CONFIGURED) return simulateLine(lineId, lineName, Date.now(), dayStart, mockMachines?.length ? mockMachines : undefined);
  return api.get<LineLive>(`/lines/${enc(lineId)}/live`, { query: { params, day_start: dayStart } });
}
