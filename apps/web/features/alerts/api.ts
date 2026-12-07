/** Alert services. Offline (no API configured) they run on the browser-only mock in ./mock. */
import { api, API_CONFIGURED, type JobCallbacks } from "@/lib/api";
import { runJob } from "@/lib/api/jobs";
import type { JobAccepted } from "@/lib/types";
import { filterQuery } from "./logic";
import { mockOps, newMockDb, type MockScenario } from "./mock";
import type { AlertFilter, AlertPage, AlertPreferences, MarkResult } from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
let mockDb = newMockDb();

export const isMockMode = () => !API_CONFIGURED;

/** `scenario` picks the list state in mock mode only (screenshots, demos); ignored with an API. */
export async function listAlerts(filter: AlertFilter, cursor?: string, scenario: MockScenario = "data"): Promise<AlertPage> {
  if (!API_CONFIGURED) {
    if (scenario === "loading") return new Promise(() => {});
    await pause(200);
    return mockOps.list(mockDb, scenario, filterQuery(filter));
  }
  return api.get<AlertPage>("/alerts", { query: { limit: 50, cursor, ...filterQuery(filter) } });
}

export async function unreadCount(): Promise<number> {
  if (!API_CONFIGURED) return mockDb.alerts.filter((a) => !a.read).length;
  return (await api.get<{ unread: number }>("/alerts/unread-count")).unread;
}

export async function markRead(ids: string[]): Promise<MarkResult> {
  if (!API_CONFIGURED) { await pause(120); return mockOps.markRead(mockDb, ids); }
  return api.post<MarkResult>("/alerts/read", { body: { ids } });
}

export async function markAllRead(): Promise<MarkResult> {
  if (!API_CONFIGURED) { await pause(120); return mockOps.markAll(mockDb); }
  return api.post<MarkResult>("/alerts/read-all");
}

export async function getPreferences(): Promise<AlertPreferences> {
  if (!API_CONFIGURED) { await pause(150); return mockDb.prefs; }
  return api.get<AlertPreferences>("/alerts/preferences");
}

export async function setDigestOptOut(optOut: boolean): Promise<AlertPreferences> {
  if (!API_CONFIGURED) { await pause(200); return mockOps.setPrefs(mockDb, optOut); }
  return api.put<AlertPreferences>("/alerts/preferences", { body: { digest_opt_out: optOut } });
}

export interface ScanResult { alerts_created: number; baseline: boolean }

/** Run the alert scan now (a background job). Mock mode finds nothing new. */
export async function scanNow(cb: JobCallbacks = {}): Promise<ScanResult> {
  if (!API_CONFIGURED) {
    for (const s of ["queued", "running"] as const) { cb.onState?.(s); await pause(400); }
    cb.onState?.("succeeded");
    return { alerts_created: 0, baseline: false };
  }
  const accepted = await api.post<JobAccepted>("/alerts/scan", { body: {}, signal: cb.signal });
  const result = await runJob<ScanResult>(
    { get: (p, o) => api.get(p, o), post: async <T,>() => accepted as unknown as T },
    "/alerts/scan", new FormData(), cb);
  if (result === null) throw new Error("The alert scan could not be started.");
  return result;
}

/** Tests only: fresh mock data. */
export function resetMock(now?: Date) {
  mockDb = newMockDb(now);
}
