/**
 * Inbox services (brief 182): gathers alerts, my in-app notifications, review items waiting and what changed on
 * my line into InboxItems. A failing source never hides the others. "Done" lives in this browser's localStorage
 * (the API has no per-item done state yet; marking an alert or notification done also marks it read there).
 * Read-only toward plant systems.
 */
import { API_CONFIGURED } from "@/lib/api";
import { listAlerts, markRead as markAlertsRead } from "../alerts/api";
import { getLine, getMachine } from "../plants/api";
import { listPending } from "../review/api";
import { getWhatChanged } from "../what-changed/api";
import { getInbox, getMyNotifications, markRead as markDeliveryRead } from "./api";
import { markDone, pruneDone, type DoneMap, type InboxItem } from "./inbox-logic";
import { alertItem, changeItems, deliveryItem, NO_WHERE, reviewItem, type Where } from "./inbox-sources";
import type { Persona } from "@/features/personas/logic";

export const INBOX_CHANGED_EVENT = "inbox:changed";
const DONE_KEY = "rl.inbox.done.v1";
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

export interface InboxData { items: InboxItem[]; failed: string[]; quiet: { start: string; end: string } | null }

export async function loadInbox(persona: Persona | null, homeLineId: string | null): Promise<InboxData> {
  const lineId = homeLineId ?? (API_CONFIGURED ? null : "line-a1");
  const [alerts, mine, review, changes, prefs] = await Promise.allSettled([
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
  ]);
  const names = ["alerts", "notifications", "review queue", "what changed"];
  const failed: string[] = [];
  const items: InboxItem[] = [];
  [alerts, mine, review, changes].forEach((r, i) => { if (r.status === "fulfilled") items.push(...(r.value as InboxItem[])); else failed.push(names[i]); });
  return { items, failed, quiet: prefs.status === "fulfilled" && prefs.value ? prefs.value.quiet_hours : null };
}

// ---- done ------------------------------------------------------------------------------------------------------

export function readDone(now = new Date()): DoneMap {
  try { return pruneDone(JSON.parse(window.localStorage.getItem(DONE_KEY) ?? "{}") as DoneMap, now); } catch { return {}; }
}

function writeDone(map: DoneMap) {
  try { window.localStorage.setItem(DONE_KEY, JSON.stringify(map)); } catch { /* storage blocked: done lasts until reload */ }
  fire();
}

/** Mark items done here and, best effort, read at the source so the Alerts page and bell agree. */
export async function markItemsDone(items: InboxItem[]): Promise<DoneMap> {
  const now = new Date();
  const next = markDone(readDone(now), items.map((i) => i.id), now, items);
  writeDone(next);
  const alertIds = items.filter((i) => i.type === "alert").map((i) => i.id.slice("alert:".length));
  const deliveryIds = items.filter((i) => i.type === "notification").map((i) => i.id.slice("notification:".length));
  await Promise.allSettled([
    alertIds.length ? markAlertsRead(alertIds) : null,
    ...deliveryIds.map((id) => markDeliveryRead(id)),
  ]);
  return next;
}

export function reopenItem(id: string): DoneMap {
  const map = readDone();
  delete map[id];
  writeDone(map);
  return map;
}
