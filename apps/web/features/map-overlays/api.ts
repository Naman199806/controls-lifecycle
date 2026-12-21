/** The overlays' reads (brief 313), all read-only: the stored shift, the PM tasks and the data health of one line. */
import { api, API_CONFIGURED } from "@/lib/api";
import { sampleReplay, sampleSignals, sampleTasks } from "./mock";
import type { PmTaskLike, Replay, SignalLike } from "./types";
import type { components } from "@/lib/api/schema";

type S = components["schemas"];
type Machines = ReadonlyArray<{ id: string; name: string }>;
const enc = encodeURIComponent;

export async function getReplay(lineId: string, start: string | null, mockMachines: Machines): Promise<Replay> {
  if (!API_CONFIGURED) return sampleReplay(lineId, mockMachines, start);
  return api.get<Replay>(`/lines/${enc(lineId)}/replay`, { query: start ? { start } : {} });
}

export async function getPmTasks(lineId: string, mockMachines: Machines): Promise<PmTaskLike[]> {
  if (!API_CONFIGURED) return sampleTasks(mockMachines);
  const r = await api.get<{ items: S["TaskOut"][] }>(`/lines/${enc(lineId)}/pm/tasks`, { query: { status: "active", limit: 200 } });
  return r.items;
}

/** Null while no live connection is turned on for the line: there is nothing to check. */
export async function getSignals(lineId: string, mockMachines: Machines): Promise<SignalLike[] | null> {
  if (!API_CONFIGURED) return sampleSignals(mockMachines);
  const r = await api.get<S["DataQualityOut"]>(`/lines/${enc(lineId)}/data-quality`, { query: { hours: 24 } });
  return r.monitored ? r.signals.map((s) => ({ machine_id: s.machine_id, findings: s.findings })) : null;
}
