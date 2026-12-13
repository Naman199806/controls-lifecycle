/**
 * One inbox (brief 182): alerts, notifications, review items waiting for me and changes on my line, as one list.
 * Pure rules, unit-tested in inbox-logic.test.ts. Nothing here decides whether a part is safe to install:
 * an item only says what happened and where to open the record.
 */
import type { Role } from "../roles/logic";

export type InboxType = "alert" | "notification" | "review" | "change";
/** What the item is about; roles pick the topics they lead with. */
export type InboxTopic = "stop" | "fault" | "part" | "work" | "summary" | "change";

export interface InboxItem {
  id: string;
  type: InboxType;
  topic: InboxTopic;
  /** What happened, in one line. */
  text: string;
  lineId: string | null;
  lineName: string | null;
  machine: string | null;
  at: string;
  /** The one button: opens the record. */
  action: { label: string; href: string };
}

export const TYPE_LABEL: Record<InboxType, string> = {
  alert: "Alerts", notification: "Notifications", review: "Review", change: "Changes",
};
export const TYPES: InboxType[] = ["alert", "notification", "review", "change"];

// ---- done (kept 30 days) --------------------------------------------------------------------------------------

export const DONE_DAYS = 30;
export type DoneMap = Record<string, { item: InboxItem; doneAt: string }>;

export function pruneDone(map: DoneMap, now: Date): DoneMap {
  const cutoff = now.getTime() - DONE_DAYS * 86_400_000;
  return Object.fromEntries(Object.entries(map).filter(([, v]) => new Date(v.doneAt).getTime() >= cutoff));
}

/** Mark these ids done. `known` supplies the item copy kept for the Done list. */
export function markDone(map: DoneMap, ids: string[], now: Date, known: InboxItem[] = []): DoneMap {
  const byId = new Map(known.map((i) => [i.id, i]));
  const out = { ...map };
  for (const id of ids) {
    const item = byId.get(id) ?? map[id]?.item;
    if (item) out[id] = { item, doneAt: now.toISOString() };
  }
  return out;
}

export const openItems = (items: InboxItem[], done: DoneMap) => items.filter((i) => !done[i.id]);

export function doneItems(done: DoneMap, now: Date): InboxItem[] {
  return Object.values(pruneDone(done, now)).sort((a, b) => (a.doneAt < b.doneAt ? 1 : -1)).map((v) => v.item);
}

// ---- grouping and filters -------------------------------------------------------------------------------------

const byNewest = (a: InboxItem, b: InboxItem) => (a.at < b.at ? 1 : a.at > b.at ? -1 : 0);
const sameDay = (a: Date, b: Date) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();

export function groupByDay(items: InboxItem[], now: Date): { today: InboxItem[]; earlier: InboxItem[] } {
  const sorted = [...items].sort(byNewest);
  return {
    today: sorted.filter((i) => sameDay(new Date(i.at), now)),
    earlier: sorted.filter((i) => !sameDay(new Date(i.at), now)),
  };
}

export interface RoleView { topics: InboxTopic[] | null; lineId: string | null }

/** The view each role opens on. Manager: line-level summaries. Maintenance: stops, faults, parts. Line owner: my line. */
export function roleView(role: Role | null, homeLineId: string | null): RoleView {
  if (role === "manager") return { topics: ["summary", "change"], lineId: null };
  if (role === "maintenance") return { topics: ["stop", "fault", "part", "work"], lineId: null };
  if (role === "line-owner") return { topics: null, lineId: homeLineId };
  return { topics: null, lineId: null };
}

export interface InboxFilter { line?: string | "all"; type?: InboxType | "all" }

/** Role view first, then the person's own filters. An explicit line choice replaces the role's line. Items with no line (plant-wide) stay in a line view. */
export function visibleItems(items: InboxItem[], view: RoleView, f: InboxFilter): InboxItem[] {
  const line = f.line && f.line !== "all" ? f.line : null;
  const roleLine = f.line === "all" ? null : view.lineId;
  return items.filter((i) => {
    if (view.topics && !view.topics.includes(i.topic)) return false;
    if (line) { if (i.lineId !== line) return false; }
    else if (roleLine && i.lineId && i.lineId !== roleLine) return false;
    if (f.type && f.type !== "all" && i.type !== f.type) return false;
    return true;
  }).sort(byNewest);
}

/** Lines present in the items, for the line filter. */
export function lineOptions(items: InboxItem[]): { id: string; name: string }[] {
  const m = new Map<string, string>();
  for (const i of items) if (i.lineId) m.set(i.lineId, i.lineName ?? i.lineId);
  return [...m].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name));
}

export const badgeCount = (n: number) => (n > 99 ? "99+" : String(n));

// ---- quiet hours ------------------------------------------------------------------------------------------------

const minutes = (hm: string) => { const [h, m] = hm.split(":").map(Number); return h * 60 + m; };

/** True when `now` (local time) is inside quiet hours; the window may cross midnight. */
export function inQuietHours(now: Date, q: { start: string; end: string } | null): boolean {
  if (!q) return false;
  const t = now.getHours() * 60 + now.getMinutes();
  const s = minutes(q.start), e = minutes(q.end);
  if (s === e) return false;
  return s < e ? t >= s && t < e : t >= s || t < e;
}

// ---- daily digest preview (what an email would say; nothing is sent) ------------------------------------------

export interface Digest {
  subject: string;
  intro: string;
  sections: { heading: string; lines: { text: string; where: string | null; href: string }[] }[];
  footer: string;
}

const WHOLE_PLANT = "Whole plant";

export function buildDigest(items: InboxItem[], now: Date): Digest {
  const footer = "This is a preview. Nothing is sent: Racklore does not send email from this page.";
  if (items.length === 0) return { subject: "Nothing needs attention", intro: "No open items on your lines today.", sections: [], footer };
  const groups = new Map<string, InboxItem[]>();
  for (const i of [...items].sort(byNewest)) {
    const k = i.lineName ?? WHOLE_PLANT;
    groups.set(k, [...(groups.get(k) ?? []), i]);
  }
  const heads = [...groups.keys()].sort((a, b) => (a === WHOLE_PLANT ? 1 : b === WHOLE_PLANT ? -1 : a.localeCompare(b)));
  const day = now.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
  return {
    subject: `${items.length} ${items.length === 1 ? "thing needs" : "things need"} attention`,
    intro: `Your daily digest for ${day}.`,
    sections: heads.map((h) => ({
      heading: h,
      lines: groups.get(h)!.map((i) => ({ text: i.text, where: i.machine, href: i.action.href })),
    })),
    footer,
  };
}
