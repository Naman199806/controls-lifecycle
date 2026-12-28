/** Brief 364: a machine's downtime comes from the server, from the same record as its line's number (rules.downtime).
 *  Nothing is added up in the browser. Demo mode has no server: these return null and the sample figures stand. */
import { api, API_CONFIGURED } from "@/lib/api";
import type { components } from "@/lib/api/schema";
import type { KpiLoss } from "../kpis/types";

export type MachineDowntimeData = components["schemas"]["MachineDowntimeOut"];

export async function getMachineDowntime(machineId: string, days = 30, end?: string): Promise<MachineDowntimeData | null> {
  if (!API_CONFIGURED) return null;
  return api.get<MachineDowntimeData>(`/machines/${encodeURIComponent(machineId)}/downtime`, { query: { days, end } });
}

/** The server's reasons in the shape the Pareto chart and table read. */
export function reasonLosses(d: MachineDowntimeData, machineName: string): KpiLoss[] {
  let cum = 0;
  return d.reasons.map((r, i) => {
    cum += r.share;
    return {
      key: `${i}:${r.reason ?? ""}`, label: r.reason ?? "No reason given", machine_id: d.machine_id, machine_name: machineName,
      machine_href: null, reason_code: null, reason_text: r.reason ?? null, minutes: r.minutes, events: r.stops,
      share: r.share, cumulative_share: Math.min(1, cum),
    };
  });
}
