/**
 * Inbox services (briefs 182, 258): gathers alerts, my in-app notifications, review items waiting and what changed on
 * my line into InboxItems. A failing source never hides the others. Done and Snooze are saved per person on the
 * server (PUT /me/inbox/state) so they follow me from phone to desk; this browser's localStorage holds the same
 * choices so the page answers at once and the offline demo works. Marking an alert or notification done also marks
 * it read at its source. Read-only toward plant systems.
 */
import { api, API_CONFIGURED } from "@/lib/api";
import { listAlerts, markRead as markAlertsRead } from "../alerts/api";
import { getLine, getMachine } from "../plants/api";
import { listPending } from "../review/api";
import { getWhatChanged } from "../what-changed/api";
import { getInbox, getMyModes, getMyNotifications, markRead as markDeliveryRead } from "./api";
import {
  markDone, pruneDone, pruneSnoozed, snoozeItems, type DoneMap, type InboxItem, type ShiftCalendar, type SnoozeMap,
} from "./inbox-logic";
import { alertItem, changeItems, deliveryItem, NO_WHERE, reviewItem, type Where } from "./inbox-sources";
import type { Persona } from "@/features/personas/logic";

export const INBOX_CHANGED_EVENT = "inbox:changed";
const DONE_KEY = "rl.inbox.done.v1";
const SNOOZE_KEY = "rl.inbox.snoozed.v1";
const MIGRATED_KEY = "rl.inbox.synced.v1";
const fire = () => { if (typeof window !== "undefined") window.dispatchEvent(new Event(INBOX_CHANGED_EVENT)); };

// Offline demo data: the mock alerts name machines the mock plant does not have.
const MOCK_WHERE: Record<string, Where> = {
  "m-filler-2": { machine: "Filler 2", lineId: "line-a1", lineName: "Filler line 1" },
  "m-packer-1": { machine: "Packer 1", lineId: "line-a2", lineName: "Packaging line 2" },
};

const whereCache = new Map<string, Promise<Where>>();
function whereOf(machineId: string | null): Promise<Where> {
  if (!machineId) return Promise.resolve(NO_WHERE);
  let p = whereCache.get(machineId);
  if (!p) {
    p = (async () => {
      try {
        const m = await getMachine(machineId);
        const l = await getLine(m.line_id).catch(() => null);
        return { machine: m.name, lineId: m.line_id, lineName: l?.name ?? null };
      } catch {
        return MOCK_WHERE[machineId] ?? NO_WHERE;
      }
    })();
    whereCache.set(machineId, p);
  }
  return p;
}

export interface InboxData {
  items: InboxItem[];
  failed: string[];
  quiet: { start: string; end: string; tz?: string | null } | null;
  /** My home line's shifts, for off-shift and "end of shift"; null when unknown. */
  calendar: ShiftCalendar | null;
  /** My in-app mode is "digest": the inbox leads with one digest instead of each item. */
  digestMode: boolean;
}

// ---- saved choices on the server ---------------------------------------------------------------------------------

interface StateEntry { item_id: string; state: "done" | "snoozed"; until: string | null; at: string; snapshot: InboxItem | null }
type PutEntry = { item_id: string; state: "done" | "snoozed" | "open"; until?: string; snapshot?: InboxItem };

const getInboxState = () => api.get<{ entries: StateEntry[] }>("/me/inbox/state").then((r) => r.entries);
const putInboxState = (entries: PutEntry[]) => api.put<{ entries: StateEntry[] }>("/me/inbox/state", { body: { entries } });

/** The API takes 100 at a time. */
async function pushState(entries: PutEntry[]) {
  if (!API_CONFIGURED) return;
  for (let i = 0; i < entries.length; i += 100) await putInboxState(entries.slice(i, i + 100));
}

function fromServer(entries: StateEntry[]): { done: DoneMap; snoozed: SnoozeMap } {
  const done: DoneMap = {}, snoozed: SnoozeMap = {};
  for (const e of entries) {
    if (!e.snapshot) continue;
    if (e.state === "done") done[e.item_id] = { item: e.snapshot, doneAt: e.at };
    else if (e.until) snoozed[e.item_id] = { item: e.snapshot, until: e.until };
  }
  return { done, snoozed };
}

/** The first time this browser meets the server, its older local choices are sent up once. */
async function migrateLocal(server: StateEntry[]) {
  try {
    if (window.localStorage.getItem(MIGRATED_KEY)) return;
    const have = new Set(server.map((e) => e.item_id));
    const local = Object.entries(readDone()).filter(([id]) => !have.has(id))
      .map(([id, v]): PutEntry => ({ item_id: id, state: "done", snapshot: v.item }));
    if (local.length) await pushState(local.slice(0, 500));
    window.localStorage.setItem(MIGRATED_KEY, "1");
  } catch { /* try again next load */ }
}

const MOCK_CALENDAR: ShiftCalendar = { tz: "UTC", shifts: [{ name: "Early", start: "06:00", end: "14:00" }, { name: "Late", start: "14:00", end: "22:00" }] };

async function loadCalendar(lineId: string | null): Promise<ShiftCalendar | null> {
  if (!API_CONFIGURED) return MOCK_CALENDAR;
  if (!lineId) return null;
  const c = await api.get<{ tz: string; shifts: { name: string; start: string; end: string }[] }>(`/lines/${encodeURIComponent(lineId)}/shift-calendar`);
  return { tz: c.tz, shifts: c.shifts };
}

export async function loadInbox(persona: Persona | null, homeLineId: string | null): Promise<InboxData> {
  const lineId = homeLineId ?? (API_CONFIGURED ? null : "line-a1");
  const [alerts, mine, review, changes, prefs, calendar, modes, saved] = await Promise.allSettled([
    listAlerts("all").then((p) => Promise.all(p.items.map(async (a) => alertItem(a, await whereOf(a.machine_id))))),
    getInbox().then(async (r) => {
      const names = new Map<string, string | null>();
      for (const d of r.items) { const m = /^\/lines\/([^/?#]+)/.exec(d.link ?? ""); if (m && !names.has(m[1])) names.set(m[1], (await getLine(m[1]).catch(() => null))?.name ?? null); }
      return r.items.map((d) => deliveryItem(d, (id) => names.get(id) ?? null));
    }),
    listPending().then((p) => p.items.map(reviewItem)),
    lineId ? getWhatChanged(lineId).then(async (w) => {
      const line = await getLine(lineId).catch(() => null);
      return changeItems(line ? { ...w, line: line.name } : w);
    }) : Promise.resolve<InboxItem[]>([]),
    persona ? getMyNotifications(persona) : Promise.resolve(null),
    loadCalendar(lineId),
    getMyModes(),
    API_CONFIGURED ? getInboxState() : Promise.resolve(null),
  ]);
  const names = ["alerts", "notifications", "review queue", "what changed"];
  const failed: string[] = [];
  const items: InboxItem[] = [];
  [alerts, mine, review, changes].forEach((r, i) => { if (r.status === "fulfilled") items.push(...(r.value as InboxItem[])); else failed.push(names[i]); });
  if (saved.status === "fulfilled" && saved.value) {
    await migrateLocal(saved.value);
    const s = fromServer(saved.value);
    writeMaps(s.done, s.snoozed);
  }
  return {
    items, failed,
    quiet: prefs.status === "fulfilled" && prefs.value?.quiet_hours ? { ...prefs.value.quiet_hours, tz: prefs.value.tz } : null,
    calendar: calendar.status === "fulfilled" ? calendar.value : null,
    digestMode: modes.status === "fulfilled" && modes.value.modes.in_app === "digest",
  };
}

// ---- done ------------------------------------------------------------------------------------------------------

export function readDone(now = new Date()): DoneMap {
  try { return pruneDone(JSON.parse(window.localStorage.getItem(DONE_KEY) ?? "{}") as DoneMap, now); } catch { return {}; }
}

export function readSnoozed(now = new Date()): SnoozeMap {
  try { return pruneSnoozed(JSON.parse(window.localStorage.getItem(SNOOZE_KEY) ?? "{}") as SnoozeMap, now); } catch { return {}; }
}

function writeSnoozed(map: SnoozeMap) {
  try { window.localStorage.setItem(SNOOZE_KEY, JSON.stringify(map)); } catch { /* storage blocked: snooze lasts until reload */ }
  fire();
}

function writeMaps(done: DoneMap, snoozed: SnoozeMap) {
  try {
    window.localStorage.setItem(DONE_KEY, JSON.stringify(done));
    window.localStorage.setItem(SNOOZE_KEY, JSON.stringify(snoozed));
  } catch { /* storage blocked */ }
  fire();
}

/** Mark items done here and on the server and, best effort, read at the source so the Alerts page and bell agree. */
export async function markItemsDone(items: InboxItem[]): Promise<DoneMap> {
  const now = new Date();
  const ids = items.map((i) => i.id);
  const next = markDone(readDone(now), ids, now, items);
  const snoozed = readSnoozed(now);
  for (const id of ids) delete snoozed[id];
  writeMaps(next, snoozed);
  const alertIds = items.filter((i) => i.type === "alert").map((i) => i.id.slice("alert:".length));
  const deliveryIds = items.filter((i) => i.type === "notification").map((i) => i.id.slice("notification:".length));
  await Promise.allSettled([
    alertIds.length ? markAlertsRead(alertIds) : null,
    ...deliveryIds.map((id) => markDeliveryRead(id)),
  ]);
  await pushState(items.map((i): PutEntry => ({ item_id: i.id, state: "done", snapshot: i })));
  return next;
}

/** Snooze items until `until`: they leave the inbox and come back then. */
export async function snoozeItemsUntil(items: InboxItem[], until: Date): Promise<SnoozeMap> {
  const now = new Date();
  const next = snoozeItems(readSnoozed(now), items.map((i) => i.id), until, items);
  writeSnoozed(next);
  await pushState(items.map((i): PutEntry => ({ item_id: i.id, state: "snoozed", until: until.toISOString(), snapshot: i })));
  return next;
}

/** Put one item back in the inbox (from Done or Snoozed). */
export async function reopenItem(id: string): Promise<{ done: DoneMap; snoozed: SnoozeMap }> {
  const done = readDone(), snoozed = readSnoozed();
  delete done[id]; delete snoozed[id];
  writeMaps(done, snoozed);
  await pushState([{ item_id: id, state: "open" }]);
  return { done, snoozed };
}
