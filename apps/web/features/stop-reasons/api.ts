/**
 * Stop reasons client (brief 211). With the API configured it calls routes/stop_reasons.py; without one it runs on the
 * small sample in ./mock so the demo build works end to end. A reason given with no signal waits in the phone's outbox
 * (use-reason-outbox.tsx) and goes through `syncReasons` later, retry-safe by client_id.
 */
import { api, API_CONFIGURED } from "@/lib/api";
import type { StopCoverage, StopHistory, StopMergeOut, StopQueue, StopReasonIn, StopReasonItemResult, StopSplitOut } from "./types";
import { mockCoverage, mockMerge, mockQueue, mockSplit, mockSync } from "./mock";

const enc = encodeURIComponent;
const tick = () => new Promise((r) => setTimeout(r, 80));
export const isSampleMode = () => !API_CONFIGURED;

export async function getMachineQueue(machineId: string, machineName = "Sample machine", lineId = "sample-line"): Promise<StopQueue> {
  if (!API_CONFIGURED) { await tick(); return mockQueue(machineId, lineId, machineName); }
  return api.get<StopQueue>(`/machines/${enc(machineId)}/stop-reasons/queue`);
}

export async function getLineQueue(lineId: string, area?: string): Promise<StopQueue> {
  if (!API_CONFIGURED) { await tick(); return mockQueue(null, lineId, "Sample machine"); }
  return api.get<StopQueue>(`/lines/${enc(lineId)}/stop-reasons/queue`, { query: area ? { area } : undefined });
}

export async function syncReasons(items: StopReasonIn[]): Promise<StopReasonItemResult[]> {
  if (!API_CONFIGURED) { await tick(); return mockSync(items); }
  return (await api.post<{ results: StopReasonItemResult[] }>("/stop-reasons/sync", { body: { items } })).results;
}

export async function mergeStops(body: { client_id: string; stop_ids: string[]; reason_id: string; note?: string }): Promise<StopMergeOut> {
  if (!API_CONFIGURED) { await tick(); return mockMerge(body.stop_ids, body.reason_id); }
  return api.post<StopMergeOut>("/stop-reasons/merge", { body });
}

export async function splitStop(stopId: string, splitAt: string): Promise<StopSplitOut> {
  if (!API_CONFIGURED) { await tick(); return mockSplit(stopId, splitAt); }
  return api.post<StopSplitOut>(`/stops/${enc(stopId)}/split`, { body: { split_at: splitAt } });
}

export async function getStopHistory(stopId: string): Promise<StopHistory> {
  if (!API_CONFIGURED) throw new Error("History needs the server.");
  return api.get<StopHistory>(`/stops/${enc(stopId)}/reasons`);
}

export async function getCoverage(lineId: string, days = 7, area?: string): Promise<StopCoverage> {
  if (!API_CONFIGURED) { await tick(); return mockCoverage(lineId); }
  return api.get<StopCoverage>(`/lines/${enc(lineId)}/stop-reasons/coverage`, { query: area ? { days, area } : { days } });
}
