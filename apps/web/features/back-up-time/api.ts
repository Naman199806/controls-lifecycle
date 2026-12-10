/** Expected back-up time (brief 152). Read-only: the API reads the line's history, it never writes to a PLC, MES or
 *  CMMS. Offline (no API configured) it runs on ./mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { mockEstimate } from "./mock";
import type { BackUpTimeEstimate, BackUpTimeQuery } from "./types";

const enc = encodeURIComponent;
const pause = (ms = 150) => new Promise((r) => setTimeout(r, ms));

export async function getBackUpTime(q: BackUpTimeQuery): Promise<BackUpTimeEstimate> {
  if (!API_CONFIGURED) { await pause(); return mockEstimate(q); }
  if ("incidentId" in q) return api.get<BackUpTimeEstimate>(`/back-up-time/incidents/${enc(q.incidentId)}`);
  return api.get<BackUpTimeEstimate>("/back-up-time", {
    query: {
      line_id: q.lineId,
      machine_id: q.machineId || undefined,
      fault_code: q.faultCode || undefined,
      at: q.at || undefined,
    },
  });
}
