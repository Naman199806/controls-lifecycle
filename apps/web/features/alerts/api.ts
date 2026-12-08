/**
 * Alert services. Offline (no API configured) they run on the browser-only mock in ./mock.
 * Service bulletin alerts (brief 108) live in GET /bulletin-alerts, not in /alerts: the first page of the
 * inbox merges the open ones in, and "read" on a bulletin acknowledges it (POST /bulletin-alerts/{id}/decision).
 */
import { api, API_CONFIGURED, type JobCallbacks } from "@/lib/api";
import { runJob } from "@/lib/api/jobs";
import type { JobAccepted } from "@/lib/types";
import type { BulletinAlert } from "../troubleshoot/fixes-types";
import { bulletinAlert, filterQuery, mergeAlerts, splitIds } from "./logic";
import { mockOps, newMockDb, type MockScenario } from "./mock";
import type { Alert, AlertFilter, AlertPage, AlertPreferences, MarkResult } from "./types";

const pause = (ms: number) => new Promise((r) => setTimeout(r, ms));
let mockDb = newMockDb();

export const isMockMode = () => !API_CONFIGURED;

const BULLETIN_LIMIT = 100;
/** Open bulletin alerts last loaded (ids are match ids), so mark-read can keep the unread count right. */
let openBulletins = new Set<string>();

/** Open bulletin alerts as inbox alerts. A failure here never hides the rest of the inbox. */
async function loadOpenBulletins(): Promise<Alert[]> {
  try {
    const page = await api.get<{ items: BulletinAlert[] }>("/bulletin-alerts", { query: { status: "open", limit: BULLETIN_LIMIT } });
    openBulletins = new Set(page.items.map((b) => b.id));
    return page.items.map(bulletinAlert);
  } catch {
    return [];
  }
}

async function acknowledge(matchIds: string[]): Promise<number> {
  await Promise.all(matchIds.map((id) =>
    api.post(`/bulletin-alerts/${encodeURIComponent(id)}/decision`, { body: { status: "acknowledged" } })));
  let n = 0;
  for (const id of matchIds) if (openBulletins.delete(id)) n += 1;
  return n;
}

/** `scenario` picks the list state in mock mode only (screenshots, demos); ignored with an API. */
export async function listAlerts(filter: AlertFilter, cursor?: string, scenario: MockScenario = "data"): Promise<AlertPage> {
  if (!API_CONFIGURED) {
    if (scenario === "loading") return new Promise(() => {});
    await pause(200);
    return mockOps.list(mockDb, scenario, filterQuery(filter));
  }
  const withBulletins = !cursor && (filter === "all" || filter === "unread" || filter === "service_bulletin");
  const [page, bulletins] = await Promise.all([
    filter === "service_bulletin" ? Promise.resolve<AlertPage | null>(null)
      : api.get<AlertPage>("/alerts", { query: { limit: 50, cursor, ...filterQuery(filter) } }),
    withBulletins ? loadOpenBulletins() : Promise.resolve([]),
  ]);
  const inboxUnread = page ? page.unread_count : await api.get<{ unread: number }>("/alerts/unread-count").then((r) => r.unread);
  return {
    items: mergeAlerts(page?.items ?? [], bulletins),
    next_cursor: page?.next_cursor ?? null,
    unread_count: inboxUnread + bulletins.length,
  };
}

export async function unreadCount(): Promise<number> {
  if (!API_CONFIGURED) return mockDb.alerts.filter((a) => !a.read).length;
  const [inbox, bulletins] = await Promise.all([
    api.get<{ unread: number }>("/alerts/unread-count"),
    api.get<{ items: unknown[] }>("/bulletin-alerts", { query: { status: "open", limit: BULLETIN_LIMIT } }).catch(() => ({ items: [] })),
  ]);
  return inbox.unread + bulletins.items.length;
}

export async function markRead(ids: string[]): Promise<MarkResult> {
  if (!API_CONFIGURED) { await pause(120); return mockOps.markRead(mockDb, ids); }
  const { inbox, bulletins } = splitIds(ids);
  const acked = bulletins.length ? await acknowledge(bulletins) : 0;
  const r = inbox.length
    ? await api.post<MarkResult>("/alerts/read", { body: { ids: inbox } })
    : { marked: 0, unread: (await api.get<{ unread: number }>("/alerts/unread-count")).unread };
  return { marked: r.marked + acked, unread: r.unread + openBulletins.size };
}

export async function markAllRead(): Promise<MarkResult> {
  if (!API_CONFIGURED) { await pause(120); return mockOps.markAll(mockDb); }
  const acked = await acknowledge([...openBulletins]);
  const r = await api.post<MarkResult>("/alerts/read-all");
  return { marked: r.marked + acked, unread: r.unread + openBulletins.size };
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
