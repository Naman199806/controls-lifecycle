/** Fault-trace services. Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS; "watch"
 *  only asks the on-site collector to read more tags. Offline (no API configured) they run on ./mock. */
import { api, API_CONFIGURED, ApiError } from "@/lib/api";
import { MOCK_AVAILABILITY, mockExplain, mockTrace, mockWatch, type MockScenario } from "./mock";
import type { Explanation, FaultTrace, PartAvailability, WatchResult } from "./types";

const enc = encodeURIComponent;
const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
const never = <T,>() => new Promise<T>(() => {});

export async function getFaultTrace(machineId: string, machineName: string, code: string, tag: string | null,
  scenario: MockScenario = "data"): Promise<FaultTrace> {
  if (!API_CONFIGURED) {
    if (scenario === "loading") return never();
    await pause(200);
    if (scenario === "error") throw new Error("Could not read this machine's PLC program (mock error).");
    return mockTrace(machineId, machineName, code, scenario, tag);
  }
  const query: Record<string, string> = { code };
  if (tag) query.tag = tag;
  return api.get<FaultTrace>(`/machines/${enc(machineId)}/fault-trace`, { query });
}

export async function watchFaultTrace(machineId: string, code: string, tag: string | null, trace: FaultTrace): Promise<WatchResult> {
  if (!API_CONFIGURED) { await pause(200); return mockWatch(machineId, trace); }
  return api.post<WatchResult>(`/machines/${enc(machineId)}/fault-trace/watch`, { body: { code, tag } });
}

export async function explainFaultTrace(machineId: string, code: string, tag: string | null, trace: FaultTrace): Promise<Explanation> {
  if (!API_CONFIGURED) { await pause(500); return mockExplain(machineId, trace); }
  return api.post<Explanation>(`/machines/${enc(machineId)}/fault-trace/explain`, { body: { code, tag } });
}

/** Brief 90's batch availability. A server without it (404) gives an empty list: the panel shows no stock line. */
export async function getAvailability(catalogNumbers: string[]): Promise<PartAvailability[]> {
  const wanted = [...new Set(catalogNumbers.filter(Boolean))];
  if (!wanted.length) return [];
  if (!API_CONFIGURED) { await pause(150); return MOCK_AVAILABILITY.filter((a) => wanted.includes(a.catalog_number)); }
  try {
    const res = await api.post<{ items: PartAvailability[] }>("/parts/availability", { body: { catalog_numbers: wanted } });
    return res.items ?? [];
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 405)) return [];
    throw e;
  }
}
